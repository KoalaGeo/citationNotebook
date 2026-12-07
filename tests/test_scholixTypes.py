"""Offline tests for citations_fun.getPublicationType_forScholex: one lookup per new DOI."""
import pandas as pd

from citations_fun import getPublicationType_forScholex as types


def test_each_new_doi_is_looked_up_once_and_known_types_are_reused(tmp_path, monkeypatch):
    """Repeated DOIs cost one lookup; last week's types and NERC datasets cost none; pub_type stays last."""
    previous = pd.DataFrame({"pub_doi": ["10.1/OLD", "10.1/failed"], "pub_type": ["journal-article", "unknown"]})
    previous.to_pickle(tmp_path / "previous.pkl")
    looked_up = []

    def fake_map(fn, items, **kw):
        looked_up.extend(items)
        return {i: ("posted-content", None) for i in items}

    monkeypatch.setattr(types, "map_parallel", fake_map)
    df = pd.DataFrame({
        "pub_doi": ["10.1/new", "10.1/new", "10.1/old", "10.1/failed", "10.5285/abc", "https://example.org/x"],
        "pub_type": ["literature", "literature", "literature", "publication", "dataset", "publication"],
        "source_id": ["scholex"] * 6,
    })
    out = types.getPublicationType(df, previous_path=tmp_path / "previous.pkl")
    assert looked_up == ["10.1/failed", "10.1/new"]                      # failed last week: looked up again
    assert out["pub_type"].tolist() == ["posted-content", "posted-content", "journal-article",
                                        "posted-content", "dataset", "publication"]
    assert list(out.columns)[-1] == "pub_type"


def test_merge_publication_types_prefers_the_specific_type():
    """The existing rule: a specific type beats 'literature', 'dataset' and a failed lookup."""
    assert types.merge_publication_types("literature", "journal-article") == "journal-article"
    assert types.merge_publication_types("journal-article", "unknown") == "journal-article"
