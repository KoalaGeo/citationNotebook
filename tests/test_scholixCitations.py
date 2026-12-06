"""Offline tests for citations_fun.getScholixCitations: the identifier each citing work is published under."""
import pytest

from citations_fun.getScholixCitations import _best_identifier


def ids(*items):
    """A Scholix ``Identifier`` list from (scheme, id, url) triples."""
    return [{"IDScheme": s, "ID": i, "IDURL": u} for s, i, u in items]


@pytest.mark.parametrize("identifiers, expected", [
    (ids(("handle", "10023/25179", None), ("doi", "10.1/ABC", None)), "10.1/ABC"),          # a DOI first
    (ids(("handle", "10023/25179", None)), "https://hdl.handle.net/10023/25179"),
    (ids(("handle", "hdl:10023/25179", None)), "https://hdl.handle.net/10023/25179"),
    (ids(("handle", "http://hdl.handle.net/10023/25179", None)), "http://hdl.handle.net/10023/25179"),
    (ids(("pmid", "31712694", None)), "https://pubmed.ncbi.nlm.nih.gov/31712694/"),
    (ids(("pmc", "7654321", None)), "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC7654321/"),
    (ids(("pmc", "PMC7654321", None)), "https://www.ncbi.nlm.nih.gov/pmc/articles/PMC7654321/"),
    (ids(("openaire", "50|od_______322::d804413855f54c89ec3a9754ef2a0097",
          "https://explore.openaire.eu/search/result?id=od_______322::d804413855f54c89ec3a9754ef2a0097")),
     "https://explore.openaire.eu/search/result?id=od_______322::d804413855f54c89ec3a9754ef2a0097"),
    (ids(("openaire", "50|od_______322::d804413855f54c89ec3a9754ef2a0097", None)),
     "50|od_______322::d804413855f54c89ec3a9754ef2a0097"),     # mergeCitations.normalise_pub_id makes it a link
    (ids(("other", "", "https://repo.example/item/1")), "https://repo.example/item/1"),
    ([], None),
])
def test_best_identifier_is_a_doi_or_a_working_link(identifiers, expected):
    """A DOI when the work has one; a handle, PMID or PMC id as a link; otherwise Scholexplorer's URL for it."""
    assert _best_identifier(identifiers) == expected
