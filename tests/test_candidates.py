"""Tests for the DataCite candidate lists (`citations.candidates`)."""

from __future__ import annotations

import csv

import pytest

from citations import candidates
from citations.publish import DATASET_COLUMNS, LINK_COLUMNS, WORK_COLUMNS, write_csv


def dataset(doi, title, centre="NGDC", registered="2020-01-01"):
    """A row of `datasets.csv`."""
    return {"doi": doi, "data_centre": centre, "title": title, "publication_year": registered[:4],
            "registered": registered, "counted_citations": 1}


def link(data_doi, citing_id, sources, citing_id_type="doi", relation_type="IsCitedBy", counted=True, centre="NGDC"):
    """A row of `links.csv`, found by `sources`."""
    return {"data_doi": data_doi, "data_centre": centre, "citing_id": citing_id, "citing_id_type": citing_id_type,
            "relation_type": relation_type, "counted": counted, "sources": sources,
            "source_relations": {s: [relation_type] for s in sources}}


def write_results(root, datasets, links, works):
    """Write the three files the lists are made from, as `publish` writes them."""
    write_csv(root / "v4" / "datasets.csv", DATASET_COLUMNS, datasets)
    write_csv(root / "v4" / "links.csv", LINK_COLUMNS, links)
    write_csv(root / "v4" / "works.csv", WORK_COLUMNS, works)


def read(path):
    """Rows of a written CSV file."""
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def as_csv(tmp_path, columns, rows):
    """Rows as they read back from a published CSV file: every value a string."""
    write_csv(tmp_path / "rows.csv", columns, rows)
    return read(tmp_path / "rows.csv")


def test_missing_paper_links_are_counted_links_datacite_does_not_have(tmp_path):
    """Only counted links that no DataCite source found are listed, with the identifier DataCite needs."""
    write_results(tmp_path, [dataset("10.5285/a", "Rocks"), dataset("10.5285/b", "Sand", centre="EIDC")], [
        link("10.5285/a", "10.1/paper", ["scholexplorer", "crossref:datacitations"]),
        link("10.5285/a", "10.1/known", ["datacite", "scholexplorer"]),
        link("10.5285/a", "10.1/meta", ["datacite:metadata"]),
        link("10.5285/a", "10.1/related", ["scholexplorer"], relation_type="References", counted=False),
        link("10.5285/a", "pmid:123", ["scholexplorer"], citing_id_type="pmid", relation_type="IsReferencedBy"),
        link("10.5285/a", "hdl:10394/1", ["overton"], citing_id_type="handle"),
        link("10.5285/a", "https://example.org/report", ["overton"], citing_id_type="url"),
        link("10.5285/b", "10.1/other", ["scholexplorer"], centre="EIDC"),
    ], [{"citing_id": "10.1/paper", "title": "A paper", "work_type": "journal-article", "issued": "2021-05"}])

    out = tmp_path / "out"
    assert candidates.main(["--results", str(tmp_path), "--centre", "NGDC", "--out", str(out)]) == 0
    rows = read(out / "missing_paper_links.csv")

    assert list(rows[0]) == candidates.MISSING_COLUMNS
    assert [(r["relatedIdentifier"], r["relatedIdentifierType"], r["relationType"]) for r in rows] == [
        ("10.1/paper", "DOI", "IsCitedBy"),
        ("10394/1", "Handle", "IsCitedBy"),
        ("123", "PMID", "IsReferencedBy"),
        ("https://example.org/report", "URL", "IsCitedBy"),
    ]
    paper = rows[0]
    assert (paper["dataset_title"], paper["citing_title"], paper["citing_work_type"], paper["issued"]) == (
        "Rocks", "A paper", "journal-article", "2021-05")
    assert paper["found_by"] == "scholexplorer crossref:datacitations"


def test_every_centre_when_no_centre_is_given(tmp_path):
    """Without a centre, every centre's missing links are listed."""
    links = [link("10.5285/a", "10.1/p", ["overton"]), link("10.5285/b", "10.1/q", ["overton"], centre="EIDC")]
    rows = candidates.missing_paper_links([], as_csv(tmp_path, LINK_COLUMNS, links), [])
    assert [r["data_centre"] for r in rows] == ["EIDC", "NGDC"]


def test_title_stem_drops_versions_years_and_punctuation():
    """Version markers, years, case and punctuation don't stop two titles matching."""
    assert candidates.title_stem("Biosphere Isotope Domains GB (V2): Interactive Website") == \
        candidates.title_stem("Biosphere isotope domains GB - interactive website, version 1.1")
    assert candidates.title_stem("UK Minerals Yearbook 2019") == candidates.title_stem("UK minerals yearbook 2020")
    assert candidates.title_stem("Seismic survey v.3") == "seismic survey"
    assert candidates.title_stem(None) == candidates.title_stem("2020") == ""


def test_version_groups_by_centre_and_title(tmp_path):
    """Datasets with matching titles in one centre form a group, in registration order, with DataCite's links shown."""
    datasets = as_csv(tmp_path, DATASET_COLUMNS, [
        dataset("10.5285/v2", "Isotope map (V2)", registered="2023-03-01"),
        dataset("10.5285/v1", "Isotope map (V1)", registered="2018-06-01"),
        dataset("10.5285/v3", "Isotope map V3", registered="2025-01-01"),
        dataset("10.5285/eidc", "Isotope map", centre="EIDC"),
        dataset("10.5285/alone", "Something else"),
        dataset("10.5285/untitled", ""),
        dataset("10.5285/untitled2", ""),
    ])
    links = as_csv(tmp_path, LINK_COLUMNS, [
        link("10.5285/v2", "10.5285/v1", ["datacite:metadata"], relation_type="IsNewVersionOf", counted=False),
        link("10.5285/v3", "10.5285/v1", ["scholexplorer"], relation_type="IsNewVersionOf", counted=False),
    ])
    rows = candidates.version_groups(datasets, links)

    assert [(r["doi"], r["group_size"], r["previous_doi"], r["linked_in_datacite"]) for r in rows] == [
        ("10.5285/v1", 3, "", "true"),
        ("10.5285/v2", 3, "10.5285/v1", "true"),
        ("10.5285/v3", 3, "10.5285/v2", "false"),
    ]
    assert {r["group"] for r in rows} == {"isotope map"}
    assert candidates.version_groups(datasets, links, centre="EIDC") == []


def test_version_groups_file(tmp_path):
    """The command writes the version groups with their columns."""
    write_results(tmp_path, [dataset("10.5285/a", "Survey 2019"), dataset("10.5285/b", "Survey 2020")], [], [])
    out = tmp_path / "out"
    candidates.main(["--results", str(tmp_path), "--out", str(out)])
    rows = read(out / "version_groups.csv")
    assert list(rows[0]) == candidates.VERSION_COLUMNS
    assert [r["doi"] for r in rows] == ["10.5285/a", "10.5285/b"]
    assert read(out / "missing_paper_links.csv") == []


def test_the_packaged_mappings_are_the_defaults():
    """`candidates.yml` ships with every section, and no file means those defaults."""
    defaults = candidates.default_mappings()
    assert candidates.load_mappings() is defaults
    assert defaults.datacite_sources == ("datacite", "datacite:*")
    assert defaults.identifier_types["doi"] == ("DOI", "bare")
    assert defaults.identifier_types["pmc"] == ("URL", "url")
    assert defaults.relation_types["IsCitedBy"] == "IsCitedBy"
    assert len(defaults.title_ignore) == 2


def test_a_config_file_changes_the_mappings(tmp_path):
    """A copy of the mappings changes the sources, identifier types and relations; a section left out keeps its default."""
    write_results(tmp_path, [dataset("10.5285/a", "Rocks V1"), dataset("10.5285/b", "Rocks V2")], [
        link("10.5285/a", "10.1/cited", ["scholexplorer"]),
        link("10.5285/a", "10.1/supplement", ["scholexplorer"], relation_type="IsSupplementTo"),
        link("10.5285/a", "pmid:123", ["overton"], citing_id_type="pmid"),
        link("10.5285/a", "10.1/meta", ["datacite:metadata"], relation_type="IsReferencedBy"),
        link("10.5285/a", "10.1/counted", ["datacite"]),
    ], [])
    config = tmp_path / "mappings.yml"
    config.write_text(
        "datacite_sources: [datacite]\n"
        "identifier_types:\n  doi: {type: DOI, value: url}\n  pmid: {type: URL, value: url}\n"
        "relation_types:\n  IsCitedBy: IsReferencedBy\n  IsSupplementTo: ~\n", encoding="utf-8")
    out = tmp_path / "out"

    assert candidates.main(["--results", str(tmp_path), "--config", str(config), "--out", str(out)]) == 0
    rows = read(out / "missing_paper_links.csv")
    assert [(r["relatedIdentifier"], r["relatedIdentifierType"], r["relationType"]) for r in rows] == [
        ("https://doi.org/10.1/cited", "DOI", "IsReferencedBy"),
        ("https://doi.org/10.1/meta", "DOI", "IsReferencedBy"),   # not listed in datacite_sources any more
        ("https://pubmed.ncbi.nlm.nih.gov/123/", "URL", "IsReferencedBy"),
    ]
    assert [r["doi"] for r in read(out / "version_groups.csv")] == ["10.5285/a", "10.5285/b"]   # default title_ignore


def test_title_ignore_changes_the_version_groups(tmp_path):
    """`title_ignore` decides which titles match."""
    config = tmp_path / "mappings.yml"
    config.write_text("title_ignore: ['\\bsheet \\w+']\n", encoding="utf-8")
    mappings = candidates.load_mappings(config)
    assert candidates.title_stem("Geology sheet SK12 (V2)", mappings) == "geology v2"
    datasets = as_csv(tmp_path, DATASET_COLUMNS, [dataset("10.5285/a", "Geology sheet SK12"),
                                                  dataset("10.5285/b", "Geology sheet NT03"),
                                                  dataset("10.5285/c", "Geology V2")])
    assert [r["doi"] for r in candidates.version_groups(datasets, [], mappings=mappings)] == ["10.5285/a", "10.5285/b"]


@pytest.mark.parametrize("text, message", [
    ("datacite_source: [datacite]\n", "unknown setting datacite_source"),
    ("datacite_sources: datacite\n", "datacite_sources must be"),
    ("identifier_types:\n  doi: DOI\n", "identifier_types must be"),
    ("identifier_types:\n  doi: {type: DOI, value: link}\n", "identifier_types must be"),
    ("relation_types: [IsCitedBy]\n", "relation_types must be"),
    ("title_ignore: ['(unclosed']\n", "is not a regular expression"),
    ("- datacite\n", "expected settings"),
    ("relation_types: {IsCitedBy: [\n", "not valid YAML"),
])
def test_a_bad_config_is_refused(tmp_path, capsys, text, message):
    """A mistake in the mappings stops the command with exit code 2 and says what is wrong; nothing is written."""
    config = tmp_path / "mappings.yml"
    config.write_text(text, encoding="utf-8")
    out = tmp_path / "out"
    assert candidates.main(["--results", str(tmp_path), "--config", str(config), "--out", str(out)]) == 2
    assert message in capsys.readouterr().err
    assert not out.exists()


def test_a_missing_config_file_is_refused(tmp_path, capsys):
    """A config file that doesn't exist stops the command with exit code 2."""
    assert candidates.main(["--config", str(tmp_path / "nowhere.yml"), "--out", str(tmp_path / "out")]) == 2
    assert "Can't read the mappings" in capsys.readouterr().err
