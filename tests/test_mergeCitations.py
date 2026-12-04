"""Offline tests for citations_fun.mergeCitations: one citation per work, and date_added carried over."""
import pandas as pd
import pytest

from citations_fun import mergeCitations as mc


@pytest.mark.parametrize("value, expected", [
    ("10.1002/2015GL065750", "10.1002/2015gl065750"),
    ("https://doi.org/10.1002/2015GL065750", "10.1002/2015gl065750"),
    ("http://dx.doi.org/10.1/X", "10.1/x"),
    ("https://dx.doi.org/https://doi.org/10.1787/09d45d55-en", "10.1787/09d45d55-en"),   # doubled, from Overton
    (" https://gov.example/Policy.pdf ", "https://gov.example/Policy.pdf"),   # URLs keep their case
    (None, None),
])
def test_normalise_pub_id(value, expected):
    """DOIs become bare and lower case; other identifiers are only trimmed."""
    assert mc.normalise_pub_id(value) == expected


def test_case_and_url_variants_of_one_doi_are_one_citation():
    """The same DOI from two sources, spelt differently, is kept once, from the first source."""
    datacite = pd.DataFrame({"data_doi": ["10.5285/D"], "pub_doi": ["https://doi.org/10.1/ABC"], "source_id": ["datacite"]})
    scholex = pd.DataFrame({"data_doi": ["10.5285/d"], "pub_doi": ["10.1/abc"], "source_id": ["scholex"]})
    merged = mc.merge_citation_dfs([datacite, scholex])
    assert merged[["data_doi", "pub_doi", "source_id"]].values.tolist() == [["10.5285/d", "10.1/abc", "datacite"]]


def test_date_added_survives_a_change_of_case():
    """A citation keeps last week's date_added when its DOI is now lower case; a new one gets today."""
    old = pd.DataFrame({"data_doi": ["10.5285/d"], "publication_doi": ["10.1/ABC"], "date_added": ["2025-01-02"]})
    new = pd.DataFrame({"data_doi": ["10.5285/d", "10.5285/d"], "publication_doi": ["10.1/abc", "10.1/new"]})
    out = mc.carry_date_added(new, old, today="2026-12-06")
    assert out["date_added"].tolist() == ["2025-01-02", "2026-12-06"]


def test_url_case_variants_of_one_page_are_one_citation():
    """The same page's URL in two cases (DataCite lower-cases them) is kept once, in the first source's spelling."""
    datacite = pd.DataFrame({"data_doi": ["10.5285/d"], "pub_doi": ["https://rand.org/rr2695.html"], "source_id": ["datacite-url"]})
    overton = pd.DataFrame({"data_doi": ["10.5285/d"], "pub_doi": ["https://rand.org/RR2695.html"], "source_id": ["overton"]})
    merged = mc.merge_citation_dfs([datacite, overton])
    assert merged["pub_doi"].tolist() == ["https://rand.org/rr2695.html"]


def test_a_work_with_no_citation_string_gets_a_link():
    """Empty citation strings become the work's doi.org or own URL; real ones are untouched."""
    df = pd.DataFrame({"pub_doi": ["10.1/a", "https://gov.example/p.pdf", "10.1/b"],
                       "pub_citation_str": ["", None, "Smith (2020). A paper."]})
    out = mc.fill_missing_citations(df)
    assert out["pub_citation_str"].tolist() == ["https://doi.org/10.1/a", "https://gov.example/p.pdf",
                                                "Smith (2020). A paper."]
