"""Offline tests for citations_fun.relationClasses: only citations and supplements are counted."""
import pandas as pd
import pytest

from citations_fun import relationClasses as rc


@pytest.mark.parametrize("relation, source, pub, klass", [
    ("is-referenced-by", "datacite-crossref", "10.1/a", "citation"),
    ("is-cited-by", "crossref", "10.1/a", "citation"),                 # from the article's reference list
    ("is-supplement-to", "datacite-related", "10.1/a", "supplement"),
    ("references", "overton", "https://gov.example/p.pdf", "citation"),
    ("IsRelatedTo/cites", "scholex", "10.1/a", "citation"),            # source cites the dataset
    ("References/references", "scholex", "10.1/a", "citation"),
    ("IsSupplementTo/issupplementto", "scholex", "10.1/a", "supplement"),
    ("IsRelatedTo/hasamongtopnsimilardocuments", "scholex", "10.5285/x", "similarity"),
    ("IsRelatedTo/isnewversionof", "scholex", "10.5285/x", "version-or-part"),
    ("IsRelatedTo/haspart", "scholex", "10.5285/x", "version-or-part"),
    ("IsRelatedTo/documents", "scholex", "10.1/a", "documentation"),
    ("IsRelatedTo/issourceof", "scholex", "10.1/a", None),             # the dataset derives from it
    ("IsRelatedTo/compiles", "scholex", "10.1/a", None),
    ("IsRelatedTo/cites", "scholex", "10.5285/other", "dataset-link"), # another NERC dataset
    ("is-referenced-by", "datacite-related", "10.5285/other", "dataset-link"),
    ("nonsense", "scholex", "10.1/a", None),
])
def test_relation_class(relation, source, pub, klass):
    """Each source's relation gets its class from the dataset's side."""
    assert rc.relation_class(relation, source, pub) == klass


def test_only_citations_and_supplements_are_counted():
    """is_counted is True for citations and supplements, and nothing else."""
    df = pd.DataFrame({"relation_type": ["IsRelatedTo/cites", "IsRelatedTo/hasamongtopnsimilardocuments",
                                         "is-supplement-to", "is-documented-by"],
                       "source_id": ["scholex", "scholex", "datacite-related", "datacite-related"],
                       "pub_doi": ["10.1/a", "10.5285/x", "10.1/b", "10.1/c"]})
    assert rc.is_counted(df).tolist() == [True, False, True, False]
