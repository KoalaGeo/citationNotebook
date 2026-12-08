"""The stage notebooks publish exactly what `python -m citations all` publishes.

Both are run against the same fake APIs (the world in test_pipeline.py), each
with its own store and results folder, and every file they publish is
compared. The notebooks are run the way papermill runs them: cell by cell,
with the parameters cell's values replaced.
"""

import json
from pathlib import Path

import pytest

from citations import citation_text, cli, db
from citations import http as citations_http

from test_pipeline import FakeFormatter, World

ROOT = Path(__file__).resolve().parent.parent
# In the order the weekly run runs them (it runs the four harvests at the same time).
NOTEBOOKS = [
    "nerc_dataset_DOIs.ipynb",
    "nerc_dataset_citations_dataCite.ipynb",
    "nerc_dataset_citations_scholix.ipynb",
    "nerc_dataset_citations_crossref.ipynb",
    "nerc_dataset_citations_overton.ipynb",
    "nerc_dataset_citations_merge_results.ipynb",
]
# Bookkeeping that differs between any two runs: the order the harvests were
# numbered in (`all` harvests the sources at the same time) and how old each
# harvest was when it was published. Every timestamp is frozen (see fake_apis).
RUN_FIELDS = ("latest_run_id", "good_run_id", "age_days")


@pytest.fixture(autouse=True)
def fake_apis(monkeypatch):
    """Every HTTP client talks to the fake world, citation strings come from a fake formatter, and the clock is frozen.

    The clock is frozen because the results record when things happened to the
    second (when each work was fetched, when the manifest was written), and two
    runs one after the other would differ there.
    """
    world = World()
    monkeypatch.setattr(db, "now_iso", lambda: "2026-12-06T23:00:00Z")
    monkeypatch.setattr(citations_http, "HttpClient", lambda *args, **kwargs: world.client())
    monkeypatch.setattr(cli, "HttpClient", lambda *args, **kwargs: world.client())
    monkeypatch.setattr(citation_text, "_session", lambda: FakeFormatter())
    monkeypatch.setenv("OVERTON_API_KEY", "test-key")
    monkeypatch.delenv("CITATIONS_MAILTO", raising=False)


def run_notebook(name, **parameters):
    """Run a notebook's code cells in order, with the parameters cell's values replaced, as papermill does."""
    notebook = json.loads((ROOT / name).read_text(encoding="utf-8"))
    namespace = {}
    for cell in notebook["cells"]:
        if cell["cell_type"] != "code":
            continue
        exec(compile("".join(cell["source"]), name, "exec"), namespace)
        if "parameters" in cell["metadata"].get("tags", []):
            namespace.update(parameters)
    return namespace


def published(results):
    """Every published file's contents, with the manifest's run numbering and ages left out."""
    files = {}
    for path in sorted(results.rglob("*")):
        if path.is_file():
            files[path.relative_to(results).as_posix()] = path.read_bytes()
    manifest = json.loads(files.pop("v4/manifest.json"))
    for info in manifest["sources"].values():
        for field in RUN_FIELDS:
            info.pop(field)
    return files, manifest


def test_every_notebook_has_a_parameters_cell():
    """Each notebook has a cell tagged "parameters", which papermill needs to inject the inputs."""
    for name in NOTEBOOKS:
        cells = json.loads((ROOT / name).read_text(encoding="utf-8"))["cells"]
        assert any("parameters" in c["metadata"].get("tags", []) for c in cells), name


def test_the_notebooks_publish_what_citations_all_publishes(tmp_path):
    """Run one stage notebook after another, then `python -m citations all`: the results are identical."""
    for name in NOTEBOOKS:
        run_notebook(name, db_path=str(tmp_path / "notebooks.sqlite"), results_dir=str(tmp_path / "notebooks"),
                     save_snapshot="")
    assert cli.main(["--db", str(tmp_path / "cli.sqlite"), "--results", str(tmp_path / "cli"), "all"]) == 0

    notebook_files, notebook_manifest = published(tmp_path / "notebooks")
    cli_files, cli_manifest = published(tmp_path / "cli")
    assert sorted(notebook_files) == sorted(cli_files) == [
        "v3/filtered_out_df.csv", "v3/latest_results.csv", "v3/latest_results.json",
        "v4/datasets.csv", "v4/datasets.json", "v4/links.csv", "v4/links.jsonl", "v4/reconciliation.csv",
        "v4/works.csv", "v4/works.json"]
    for name in cli_files:
        assert notebook_files[name] == cli_files[name], name
    assert notebook_manifest == cli_manifest
    assert cli_manifest["counts"]["counted_links"] == 7   # dataset C citing A counts; a preprint beside its article does not


def test_a_failed_harvest_fails_its_notebook(tmp_path, monkeypatch):
    """A harvest that is not a success fails the notebook, so the Action goes red; the store keeps the good harvest."""
    def unavailable(self, path, params):
        raise citations_http.HttpError("HTTP 503")

    db_path = str(tmp_path / "s.sqlite")
    run_notebook("nerc_dataset_DOIs.ipynb", db_path=db_path, save_snapshot="")
    monkeypatch.setattr(World, "scholix", unavailable)
    with pytest.raises(RuntimeError, match="Scholexplorer harvest partial"):
        run_notebook("nerc_dataset_citations_scholix.ipynb", db_path=db_path)


def test_publishing_blocked_by_a_guard_fails_the_merge_notebook(tmp_path):
    """With no harvests, the guards block publishing: the notebook fails and nothing is written."""
    db_path, results = str(tmp_path / "s.sqlite"), tmp_path / "Results"
    run_notebook("nerc_dataset_DOIs.ipynb", db_path=db_path, save_snapshot="")
    with pytest.raises(RuntimeError, match="Merge failed|Publishing blocked"):
        run_notebook("nerc_dataset_citations_merge_results.ipynb", db_path=db_path, results_dir=str(results))
    assert not (results / "v4").exists()
