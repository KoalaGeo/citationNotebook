"""Offline tests for citations_fun.filterCitations: what the merge excludes, and that it keeps a record."""
import pandas as pd
import pytest

from citations_fun.filterCitations import filterCitations


def row(**kw):
    """One merged citation row; keyword arguments override the defaults."""
    base = {"data_doi": "10.5285/d", "pub_doi": "10.1/w", "pub_title": "A study", "pub_type": "journal-article",
            "publicationYear": "2021", "data_publication_year": 2020.0, "relation_type": "is-referenced-by",
            "source_id": "datacite-crossref", "data_title": "A dataset"}
    base.update(kw)
    return base


def kept_and_filtered(*rows):
    """The pub_dois kept and filtered out."""
    kept, filtered = filterCitations(pd.DataFrame(list(rows)))
    return kept["pub_doi"].tolist(), filtered["pub_doi"].tolist()


@pytest.mark.parametrize("kw", [
    dict(pub_doi="10.5285/D"),                                        # the dataset itself, any case
    dict(pub_title="Comment on essd-2021-65"),
    dict(pub_title="Author response to RC1"),                         # was not filtered
    dict(pub_title="final Response"),                                 # case no longer matters
    dict(pub_type="peer-review"),
    dict(pub_doi="10.5194/egusphere-egu21-123"),                      # EGU General Assembly abstract
    dict(pub_doi="10.5194/EGUsphere-EGU2020-19204"),
    dict(pub_doi="10.15468/dl.abc"),                                  # GBIF download
    dict(publicationYear="2018", data_publication_year=2020.0),       # two years before the data
])
def test_excluded_and_kept_on_record(kw):
    """Each rule excludes its row, and the row is kept in filtered_out_df."""
    kept, filtered = kept_and_filtered(row(**kw))
    assert kept == [] and len(filtered) == 1


@pytest.mark.parametrize("kw", [
    dict(),
    dict(pub_doi="10.5194/egusphere-2023-1156", pub_type="posted-content"),   # an EGUsphere preprint
    dict(pub_doi="10.5194/egusphere-2022-1189-v2"),
    dict(publicationYear="2019", data_publication_year=2020.0),       # one year before: normal
    dict(publicationYear="Info not given"),                           # unknown year: kept, not dropped
])
def test_included(kw):
    """Preprints, works a year older than the data and works with no year are kept."""
    kept, filtered = kept_and_filtered(row(**kw))
    assert len(kept) == 1 and filtered == []


@pytest.mark.parametrize("kw", [
    dict(relation_type="IsRelatedTo/hasamongtopnsimilardocuments", source_id="scholex"),
    dict(relation_type="IsRelatedTo/isnewversionof", source_id="scholex"),
    dict(relation_type="IsRelatedTo/issourceof", source_id="scholex"),
])
def test_links_that_are_not_citations_are_filtered_out(kw):
    """Similarity, version, dataset-to-dataset and outgoing links are not counted, but kept on record."""
    kept, filtered = kept_and_filtered(row(**kw))
    assert kept == [] and len(filtered) == 1


def test_a_dataset_no_longer_in_the_inventory_is_filtered_out():
    """A link whose dataset has no inventory details (no title) is kept on record, not published."""
    kept, filtered = kept_and_filtered(row(data_title=None), row(pub_doi="10.1/ok", data_title="A dataset"))
    assert kept == ["10.1/ok"] and filtered == ["10.1/w"]


def test_the_same_work_twice_is_filtered_out():
    """A preprint whose article is also there goes to the filtered-out rows, not the results."""
    from citations_fun.filterCitations import filterCitations
    base = {"data_doi": "10.5285/d", "data_title": "A dataset", "data_publication_year": 2020.0,
            "relation_type": "IsRelatedTo/cites", "source_id": "scholex", "pub_authors": ["Smith, Jo"],
            "pub_title": "Greenland ice sheet mass balance from 1992 to 2020", "publicationYear": "2025"}
    df = pd.DataFrame([{**base, "pub_doi": "10.5194/essd-2025-67", "pub_type": "posted-content"},
                       {**base, "pub_doi": "10.5194/essd-18-1243-2026", "pub_type": "journal-article"}])
    kept, filtered = filterCitations(df)
    assert kept["pub_doi"].tolist() == ["10.5194/essd-18-1243-2026"]
    assert filtered["pub_doi"].tolist() == ["10.5194/essd-2025-67"]


def test_an_older_nerc_dataset_citing_another_is_not_checked_for_predating():
    """A NERC dataset older than the dataset it cites is kept, as in v4; an article as old is still filtered out."""
    older = dict(relation_type="IsRelatedTo/cites", source_id="scholex", publicationYear="2018",
                 data_publication_year=2021.0)
    kept, filtered = kept_and_filtered(row(pub_doi="10.5285/older-dataset", **older))
    assert len(kept) == 1 and filtered == []
    kept, filtered = kept_and_filtered(row(pub_doi="10.1/older-paper", **older))
    assert kept == [] and len(filtered) == 1


def test_a_nerc_dataset_citing_another_is_kept():
    """Another NERC dataset citing the dataset counts, as in DataCite's citationCount; a similar one doesn't."""
    kept, filtered = kept_and_filtered(row(relation_type="IsRelatedTo/cites", source_id="scholex", pub_doi="10.5285/other"))
    assert len(kept) == 1 and filtered == []
    kept, filtered = kept_and_filtered(row(relation_type="IsRelatedTo/hasamongtopnsimilardocuments", source_id="scholex",
                                           pub_doi="10.5285/other"))
    assert kept == [] and len(filtered) == 1
