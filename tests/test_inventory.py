"""Offline tests for citations_fun.getNERCDataDOIs: cursor paging, repeats and the completeness check."""
import json

import pytest

from citations_fun import getNERCDataDOIs as inventory


def record(doi, publisher="NERC EDS UK Polar Data Centre", citations=0, related=None):
    """A minimal DataCite record."""
    return {"id": doi, "attributes": {"doi": doi, "publisher": publisher, "titles": [{"title": f"Dataset {doi}"}],
                                      "publicationYear": "2020", "creators": [{"name": "Bloggs, Jo"}],
                                      "citationCount": citations, "relatedIdentifiers": related}}


class FakeResponse:
    """Just enough of a requests response."""

    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def json(self):
        """The payload."""
        return self.payload

    def raise_for_status(self):
        """Raise for an error status, as requests does."""
        if self.status_code != 200:
            raise inventory.requests.HTTPError(f"HTTP {self.status_code}")


class FakeSession:
    """Answers two cursor pages; the second repeats a record. `total` is what DataCite reports."""

    def __init__(self, total=3, fail_second_page=False):
        self.total, self.fail, self.calls = total, fail_second_page, []

    def mount(self, prefix, adapter):
        """Ignored."""

    def get(self, url, headers=None, params=None, timeout=None):
        """Page 1 from the first request, page 2 from the next link."""
        self.calls.append((url, params))
        if params is not None:
            assert params["page[cursor]"] == 1 and params["client-id"] == "bl.nerc"
            related = [{"relationType": "IsReferencedBy", "relatedIdentifier": "10.1/paper", "relatedIdentifierType": "DOI"},
                       {"relationType": "IsPartOf", "relatedIdentifier": "https://example.org/series"},
                       {"relationType": "IsCitedBy"}]   # no identifier: left out
            return FakeResponse({"data": [record("10.5285/a", citations=2, related=related), record("10.5285/b")],
                                 "meta": {"total": self.total},
                                 "links": {"next": "https://api.datacite.org/dois?page%5Bcursor%5D=xyz"}})
        if self.fail:
            return FakeResponse({}, status=503)
        return FakeResponse({"data": [record("10.5285/c", "NERC EDS British Oceanographic Data Centre"),
                                      record("10.5285/b")], "meta": {"total": self.total}, "links": {}})


@pytest.fixture
def in_tmp(tmp_path, monkeypatch):
    """Run in an empty folder, so the inventory file is written there."""
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_cursor_paging_drops_repeats_and_writes_the_inventory(in_tmp, monkeypatch):
    """Both cursor pages are read, the repeated record is dropped, and the file keeps the usual keys."""
    session = FakeSession(total=3)
    monkeypatch.setattr(inventory.requests, "Session", lambda: session)
    rows = inventory.getNERCDataDOIs()
    assert [r["data_doi"] for r in rows] == ["10.5285/a", "10.5285/b", "10.5285/c"]
    assert session.calls[1] == ("https://api.datacite.org/dois?page%5Bcursor%5D=xyz", None)
    written = json.loads((in_tmp / "Results/intermediate_data/nerc_datacite_dois.json").read_text())
    assert written == rows
    assert set(rows[0]) == {"data_publisher", "data_doi", "data_title", "data_publication_year", "data_authors",
                            "data_citation_count", "data_related_identifiers", "data_page_number", "data_self_link"}
    assert rows[0]["data_citation_count"] == 2 and rows[0]["data_publisher"] == "Polar Data Centre (PDC)"
    assert rows[2]["data_publisher"] == "British Oceanographic Data Centre (BODC)"


def test_a_short_inventory_is_not_written(in_tmp, monkeypatch):
    """When fewer unique DOIs arrive than DataCite reports, it raises and writes nothing."""
    monkeypatch.setattr(inventory.requests, "Session", lambda: FakeSession(total=4))
    with pytest.raises(inventory.InventoryIncomplete, match="3 unique DOIs retrieved but DataCite reports 4"):
        inventory.getNERCDataDOIs()
    assert not (in_tmp / "Results/intermediate_data/nerc_datacite_dois.json").exists()


def test_a_failed_page_fails_the_stage(in_tmp, monkeypatch):
    """A page that fails is not skipped: it raises and writes nothing."""
    monkeypatch.setattr(inventory.requests, "Session", lambda: FakeSession(fail_second_page=True))
    with pytest.raises(inventory.requests.HTTPError):
        inventory.getNERCDataDOIs()
    assert not (in_tmp / "Results/intermediate_data/nerc_datacite_dois.json").exists()


def test_each_record_keeps_its_related_identifiers(in_tmp, monkeypatch):
    """The inventory keeps each record's related identifiers, as [relationType, relatedIdentifier] pairs."""
    monkeypatch.setattr(inventory.requests, "Session", lambda: FakeSession())
    inventory.getNERCDataDOIs()
    written = json.loads((in_tmp / "Results/intermediate_data/nerc_datacite_dois.json").read_text())
    related = {r["data_doi"]: r["data_related_identifiers"] for r in written}
    assert related["10.5285/a"] == [["IsReferencedBy", "10.1/paper"], ["IsPartOf", "https://example.org/series"]]
    assert related["10.5285/b"] == []
