"""Offline tests for citations_fun.getOvertonCitations: every cited dataset, and no key in the code."""
import pandas as pd
import pytest

from citations_fun import getOvertonCitations as overton


def test_every_cited_nerc_dataset_gets_a_row():
    """A document citing two NERC datasets gives two rows; repeats and non-NERC DOIs are left out."""
    docs = pd.DataFrame([{
        "title": "A policy", "document_url": "https://gov.example/policy.pdf",
        "highlights": [{"type": "references", "doi": "10.5285/AAAA"}, {"doi": "10.5285/bbbb"},
                       {"type": "references", "doi": "10.5285/aaaa"}, {"doi": "10.1000/not-nerc"}],
    }, {"title": "No highlights", "document_url": "https://gov.example/other.pdf", "highlights": None}])
    out = overton.explode_highlights(docs, {"10.5285/aaaa", "10.5285/bbbb"})
    assert out[["doi", "type"]].values.tolist() == [["10.5285/aaaa", "references"], ["10.5285/bbbb", "references"]]
    assert out["title"].tolist() == ["A policy", "A policy"]


def test_without_a_key_it_fails_rather_than_publishing_nothing(monkeypatch):
    """No OVERTON_API_KEY: the stage raises, so the previous results are kept."""
    monkeypatch.delenv("OVERTON_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="OVERTON_API_KEY is not set"):
        overton.getOvertonCitations(pd.DataFrame({"data_doi": ["10.5285/aaaa"]}))


def test_the_key_is_hidden_in_messages():
    """An error message carrying the request URL never shows the key."""
    message = "500 Server Error for url: https://app.overton.io/documents.php?format=json&api_key=SECRET&page=2"
    assert "SECRET" not in overton.redact(message) and "api_key=***&page=2" in overton.redact(message)


def test_the_key_is_not_in_the_code():
    """No key is written in the module: it comes from the environment."""
    import re
    assert not re.search(r"api_key\s*=\s*[\"']", open(overton.__file__).read())
