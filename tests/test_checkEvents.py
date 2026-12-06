"""Offline tests for citations_fun.checkEvents: DataCite events whose link is no longer in either record are dropped."""
import pandas as pd
import pytest

from citations_fun import checkEvents as ce


def inventory(*records):
    """An inventory from (doi, [[relationType, relatedIdentifier], ...]) pairs."""
    return pd.DataFrame([{"data_doi": doi, "data_related_identifiers": rels} for doi, rels in records])


def events(*rows):
    """Events as `getDataCiteCitations_relationTypes` gives them: (data_doi, pub_doi, source_id)."""
    return pd.DataFrame([{"pub_doi": pub, "source_id": src, "relation_type": "is-referenced-by", "data_doi": doi}
                         for doi, pub, src in rows])


@pytest.mark.parametrize("value, key", [
    ("https://doi.org/10.1/ABC", "10.1/abc"),
    ("10.1016/10.1111/jbi.13501", "10.1111/jbi.13501"),
    ("https://www.frontiersin.org/articles/10.3389/ffgc.2022.880963/full", "10.3389/ffgc.2022.880963"),
    ("https://www.frontiersin.org/articles/10.3389/ffgc.2022.880963https://www.frontiersin.org/articles/x",
     "10.3389/ffgc.2022.880963"),
    ("https://pubs.acs.org/doi/10.1021/acs.est.9b02292", "10.1021/acs.est.9b02292"),
    ("https://onlinelibrary.wiley.com/doi/abs/10.1002/hyp.10616/abstract", "10.1002/hyp.10616"),
    ("http://www.gov.example/Report/", "gov.example/report"),
    ("https://data.bas.ac.uk/metadata.php?id=gb%2fnerc%2fbas%2fpdc%2f01167", "data.bas.ac.uk/metadata.php?id=gb/nerc/bas/pdc/01167"),
])
def test_link_keys(value, key):
    """Each spelling of a work gives the key it is compared on: its DOI, or its URL without scheme, www. or slash."""
    assert key in ce.link_keys(value)


def test_an_event_still_in_the_record_is_kept_however_it_is_written():
    """An event whose link the dataset's record still has is kept: doi.org URL or bare DOI, any case, a DOI in a URL."""
    inv = inventory(("10.5285/a", [["IsReferencedBy", "10.1/ABC"], ["IsReferencedBy", "https://www.Gov.example/report/"],
                                   ["IsSupplementTo", "10.3389/ffgc.2022.880963"]]))
    ev = events(("10.5285/a", "https://doi.org/10.1/abc", "datacite-crossref"),
                ("10.5285/A", "http://gov.example/report", "datacite-url"),
                ("10.5285/a", "https://www.frontiersin.org/articles/10.3389/ffgc.2022.880963", "datacite-url"))
    assert len(ce.drop_stale_events(ev, inv)) == 3


def test_a_percent_encoded_url_is_the_same_link():
    """DataCite's event writes the record's URL percent-encoded and lower case; it is still the same link."""
    inv = inventory(("10.5285/a", [["IsReferencedBy", "https://data.bas.ac.uk/metadata.php?id=GB/NERC/BAS/PDC/01167"]]))
    ev = events(("10.5285/a", "https://data.bas.ac.uk/metadata.php?id=gb%2fnerc%2fbas%2fpdc%2f01167", "datacite-url"))
    assert len(ce.drop_stale_events(ev, inv)) == 1


def test_an_event_the_record_no_longer_has_is_dropped():
    """A discussion paper replaced by the final paper, and a URL replaced by a DOI, are dropped."""
    inv = inventory(("10.5285/a", [["IsReferencedBy", "10.5194/essd-12-87-2020"]]),
                    ("10.5285/b", [["IsReferencedBy", "10.7717/peerj.7296"]]))
    ev = events(("10.5285/a", "https://doi.org/10.5194/essd-2019-74", "datacite-crossref"),
                ("10.5285/a", "https://doi.org/10.5194/essd-12-87-2020", "datacite-crossref"),
                ("10.5285/b", "https://peerj.com/manuscripts/29426", "datacite-url"))
    kept = ce.drop_stale_events(ev, inv)
    assert kept["pub_doi"].tolist() == ["https://doi.org/10.5194/essd-12-87-2020"]


def test_an_event_stated_by_the_other_record_is_kept():
    """"A is referenced by B" stays when B's record says it references A, though A's record doesn't say so."""
    inv = inventory(("10.5285/a", []), ("10.5285/b", [["References", "10.5285/A"]]))
    ev = events(("10.5285/a", "https://doi.org/10.5285/b", "datacite-related"),
                ("10.5285/a", "https://doi.org/10.5285/c", "datacite-related"))
    assert ce.drop_stale_events(ev, inv)["pub_doi"].tolist() == ["https://doi.org/10.5285/b"]


def test_an_event_in_the_citation_list_is_kept():
    """A link in the dataset's DataCite citation list (the list behind citationCount) is kept."""
    inv = inventory(("10.5285/a", []), ("10.5285/b", [["IsReferencedBy", "10.1/other"]]))
    ev = events(("10.5285/a", "https://doi.org/10.1/zenodo.5", "datacite-related"))
    cited = pd.DataFrame({"pub_doi": ["https://doi.org/10.1/ZENODO.5"], "source_id": ["datacite"],
                          "relation_type": ["is-cited-by"], "data_doi": ["10.5285/a"]})
    assert len(ce.drop_stale_events(ev, inv, cited)) == 1
    assert len(ce.drop_stale_events(ev, inv)) == 0


def test_a_dataset_not_in_the_inventory_is_left_to_the_merge():
    """An event for a dataset no longer in the inventory is kept here; the merge filters it out."""
    inv = inventory(("10.5285/a", [["IsReferencedBy", "10.1/x"]]))
    assert len(ce.drop_stale_events(events(("10.5285/gone", "https://doi.org/10.1/y", "datacite-crossref")), inv)) == 1


@pytest.mark.parametrize("inv", [
    pd.DataFrame({"data_doi": ["10.5285/a"]}),                                    # an inventory written before the field
    pd.DataFrame({"data_doi": ["10.5285/a"], "data_related_identifiers": [[]]}),  # no record lists anything: not believable
])
def test_without_related_identifiers_nothing_is_dropped(inv, capsys):
    """An inventory with no related identifiers at all checks nothing, and says so."""
    ev = events(("10.5285/a", "https://doi.org/10.1/x", "datacite-crossref"))
    assert len(ce.drop_stale_events(ev, inv)) == 1
    assert "not checking" in capsys.readouterr().out


def test_no_events():
    """No events in, no events out."""
    inv = inventory(("10.5285/a", [["IsReferencedBy", "10.1/x"]]))
    assert ce.drop_stale_events(events(), inv).empty
