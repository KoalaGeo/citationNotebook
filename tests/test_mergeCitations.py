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


def row(pub_doi, relation_type, source_id, data_doi="10.5285/d", pub_date="2020-01-01"):
    """One source's row for a dataset and a publication."""
    return {"data_doi": data_doi, "pub_doi": pub_doi, "relation_type": relation_type, "source_id": source_id,
            "pub_date": pub_date}


def test_a_citation_wins_over_a_similarity_link_to_the_same_work():
    """Scholexplorer's "similar documents" row for a pair it also says cites the dataset doesn't hide the citation."""
    scholex = pd.DataFrame([row("10.1/a", "IsRelatedTo/hasamongtopnsimilardocuments", "scholex"),
                            row("10.1/a", "IsRelatedTo/cites", "scholex"),
                            row("10.1/b", "IsRelatedTo/hasamongtopnsimilardocuments", "scholex")])
    merged = mc.merge_citation_dfs([scholex])
    assert merged[["pub_doi", "relation_type"]].values.tolist() == [
        ["10.1/a", "IsRelatedTo/cites"], ["10.1/b", "IsRelatedTo/hasamongtopnsimilardocuments"]]


def test_a_citation_from_a_later_source_wins_over_another_relation():
    """A DataCite row that isn't a citation doesn't hide another source's citation; among citations the first source wins."""
    datacite = pd.DataFrame([row("10.1/a", "is-documented-by", "datacite-related"),
                             row("10.1/b", "is-referenced-by", "datacite-crossref")])
    scholex = pd.DataFrame([row("10.1/a", "IsRelatedTo/cites", "scholex"), row("10.1/b", "IsRelatedTo/cites", "scholex")])
    merged = mc.merge_citation_dfs([datacite, scholex])
    assert merged[["pub_doi", "source_id"]].values.tolist() == [["10.1/b", "datacite-crossref"], ["10.1/a", "scholex"]]


@pytest.mark.parametrize("value, expected", [
    ("10.1016/10.1111/jbi.13501", "10.1111/jbi.13501"),            # doubled prefix, from DataCite relations
    ("https://doi.org/10.1016/10.1038/NATURE21709", "10.1038/nature21709"),
    ("10.1016/10.1007/10.1038/x", "10.1038/x"),
    ("10.1016/j.jenvrad.2017.06.024", "10.1016/j.jenvrad.2017.06.024"),
    ("10.1121/10.0020514", "10.1121/10.0020514"),       # a real DOI whose suffix starts "10." (no second slash)
    ("50|od_______322::d804413855f54c89ec3a9754ef2a0097",
     "https://explore.openaire.eu/search/result?id=od_______322::d804413855f54c89ec3a9754ef2a0097"),
    ("dedup_wf_002::a4763df68f9562c14a41422579c3186f",
     "https://explore.openaire.eu/search/result?id=dedup_wf_002::a4763df68f9562c14a41422579c3186f"),
])
def test_normalise_pub_id_repairs_identifiers(value, expected):
    """A doubled DOI prefix is dropped, and a raw OpenAIRE id becomes a link to its OpenAIRE page."""
    assert mc.normalise_pub_id(value) == expected


def test_a_doubled_doi_prefix_is_the_same_work():
    """`10.1016/10.1111/jbi.13501` and `10.1111/jbi.13501` for one dataset are one citation."""
    datacite = pd.DataFrame([row("10.1016/10.1111/jbi.13501", "is-referenced-by", "datacite-crossref")])
    scholex = pd.DataFrame([row("10.1111/jbi.13501", "IsRelatedTo/cites", "scholex")])
    merged = mc.merge_citation_dfs([datacite, scholex])
    assert merged["pub_doi"].tolist() == ["10.1111/jbi.13501"]


@pytest.mark.parametrize("a, b", [
    ("https://www.gov.scot/publications/indicator", "https://www.gov.scot/publications/indicator/"),
    ("50|od_______322::d804413855f54c89ec3a9754ef2a0097",
     "https://explore.openaire.eu/search/result?id=od_______322%3A%3Ad804413855f54c89ec3a9754ef2a0097"),
    ("10023/25179", "https://hdl.handle.net/10023/25179"),             # a bare handle, as earlier runs wrote it
    ("http://hdl.handle.net/10023/25179", "https://hdl.handle.net/10023/25179"),
    ("31712694", "https://pubmed.ncbi.nlm.nih.gov/31712694/"),        # a bare PMID, as earlier runs wrote it
    ("PMC7654321", "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC7654321/"),
])
def test_one_work_written_two_ways_has_one_key(a, b):
    """Spellings of one work's identifier compare equal, so it is one citation and keeps its date_added."""
    assert mc.pub_key(a) == mc.pub_key(b)


def test_different_works_keep_different_keys():
    """Removing the forms doesn't make different works equal."""
    keys = {mc.pub_key(v) for v in ["https://hdl.handle.net/10023/25179", "https://hdl.handle.net/10023/25180",
                                    "https://pubmed.ncbi.nlm.nih.gov/31712694/", "10.1/31712694",
                                    "https://gov.example/report", "https://gov.example/report/annex"]}
    assert len(keys) == 6


def test_date_added_survives_the_change_to_links():
    """Last week's raw OpenAIRE id, bare handle and bare PMID keep their date_added now they are written as links."""
    old = pd.DataFrame({"data_doi": ["10.5285/d"] * 3,
                        "publication_doi": ["50|od_______322::d804413855f54c89ec3a9754ef2a0097", "10023/25179", "31712694"],
                        "date_added": ["2025-01-02", "2025-02-03", "2025-03-04"]})
    new = pd.DataFrame({"data_doi": ["10.5285/d"] * 3, "publication_doi": [
        "https://explore.openaire.eu/search/result?id=od_______322::d804413855f54c89ec3a9754ef2a0097",
        "https://hdl.handle.net/10023/25179", "https://pubmed.ncbi.nlm.nih.gov/31712694/"]})
    out = mc.carry_date_added(new, old, today="2026-12-06")
    assert out["date_added"].tolist() == ["2025-01-02", "2025-02-03", "2025-03-04"]


@pytest.mark.parametrize("value, expected", [
    (False, None),            # Overton, for a document with no date
    (None, None),             # Scholexplorer
    (float("nan"), None),
    ("", None),
    ("False", None),
    (" 2019-06-12 ", "2019-06-12"),
    ("12/6/2019", "12/6/2019"),
    ("Info not given", "Info not given"),
])
def test_clean_pub_date(value, expected):
    """A source's "no date" (False, None, empty) becomes None; real dates are kept as they are."""
    assert mc.clean_pub_date(value) == expected


def test_merged_rows_have_no_false_dates():
    """Overton's `False` date is not published as the text "False"."""
    overton = pd.DataFrame([row("https://gov.example/p", "references", "overton", pub_date=False)])
    assert mc.merge_citation_dfs([overton])["pub_date"].tolist() == [None]


@pytest.mark.parametrize("value, expected", [
    ("12/6/2019", "2019"), ("2019-06-12", "2019"), ("2019", "2019"),
    ("Info not given", None), (None, None), (False, None),
])
def test_pub_year(value, expected, capsys):
    """The year of a D/M/YYYY or ISO date; None, quietly, when there is no date."""
    assert mc.pub_year(value) == expected
    assert capsys.readouterr().out == ""
