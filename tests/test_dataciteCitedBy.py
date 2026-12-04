"""Offline tests for citations_fun.getDataCiteCitedBy: the citations DataCite counts, from either side."""
import pandas as pd
import pytest

from citations_fun import getDataCiteCitedBy as cited
from citations_fun.checkResults import ResultRefused

A, B = "10.5285/aaaa", "10.5285/bbbb"


class FakeResponse:
    """Just enough of a requests response."""

    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def json(self):
        """The payload."""
        return self.payload

    def raise_for_status(self):
        """Raise for an error status, as requests does."""
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def event(subj, obj, relation, source):
    """One DataCite event."""
    return {"attributes": {"subj-id": f"https://doi.org/{subj}", "obj-id": f"https://doi.org/{obj}",
                           "relation-type-id": relation, "source-id": source}}


class FakeSession:
    """Dataset A is cited by three works: one stated by an article's reference list (article
    references A), one stated from A's side, and one with no event. B fails."""

    def get(self, url, params=None, timeout=None):
        """Answer the record and events requests."""
        if url.endswith(f"/dois/{A}"):
            return FakeResponse({"data": {"relationships": {"citations": {"data": [
                {"id": "10.1/ARTICLE"}, {"id": "10.1/meta"}, {"id": "10.1/silent"}, {"id": A}]}}}})
        if url.endswith(f"/dois/{B}"):
            return FakeResponse({}, status=503)
        if url.endswith("/events"):
            assert params["doi"] == A
            return FakeResponse({"data": [
                event("10.1/article", A, "references", "crossref"),          # article references dataset
                event(A, "10.1/meta", "is-referenced-by", "datacite-related"),
                event(A, "10.1/other", "is-referenced-by", "datacite-related"),  # not in the counted list
            ], "links": {}})
        raise AssertionError(url)


def test_counted_citations_are_labelled_from_the_datasets_side(monkeypatch):
    """Each counted citation gets its event's relation, turned round when the dataset is the object."""
    limiter = cited.RateLimiter(1000)
    rows = cited.fetch_cited(FakeSession(), A, limiter)
    assert rows == [
        ["https://doi.org/10.1/article", "crossref", "is-referenced-by", A],
        ["https://doi.org/10.1/meta", "datacite-related", "is-referenced-by", A],
        ["https://doi.org/10.1/silent", "datacite", "is-cited-by", A],   # counted, but no event: kept
    ]


def test_only_cited_datasets_are_fetched_and_failures_refuse_the_results(monkeypatch):
    """Datasets with no citationCount are not fetched; a dataset that fails counts against the 2% limit."""
    monkeypatch.setattr(cited, "map_parallel", lambda fn, items, **kw: {i: (fn(FakeSession(), i), None)
                                                                          if i != B else (None, RuntimeError("503"))
                                                                          for i in items})
    inventory = pd.DataFrame({"data_doi": [A, "10.5285/uncited"], "data_citation_count": [4, 0]})
    df = cited.getDataCiteCitedBy(inventory)
    assert list(df.columns) == ["pub_doi", "source_id", "relation_type", "data_doi"] and len(df) == 3
    inventory = pd.DataFrame({"data_doi": [A, B], "data_citation_count": [4, 1]})
    with pytest.raises(ResultRefused, match="1 of 2 requests failed"):
        cited.getDataCiteCitedBy(inventory)


def test_add_cited_by_adds_only_new_citations():
    """A citation the relation-type query already found, in any case, is not added again."""
    events = pd.DataFrame({"pub_doi": ["https://doi.org/10.1/META"], "source_id": ["datacite-related"],
                           "relation_type": ["is-referenced-by"], "data_doi": [A]})
    new = pd.DataFrame({"pub_doi": ["https://doi.org/10.1/meta", "https://doi.org/10.1/article"],
                        "source_id": ["datacite-related", "crossref"],
                        "relation_type": ["is-referenced-by", "is-referenced-by"], "data_doi": [A, A]})
    combined = cited.add_cited_by(events, new)
    assert combined["pub_doi"].tolist() == ["https://doi.org/10.1/META", "https://doi.org/10.1/article"]
