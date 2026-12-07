"""Offline tests for citations_fun.workTypes: one vocabulary for publication types, Crossref's."""
import pandas as pd
import pytest

from citations_fun.workTypes import crossref_type, normalise_types


@pytest.mark.parametrize("value, source, expected", [
    ("journal-article", "scholex", "journal-article"),
    ("article-journal", "datacite-related", "journal-article"),      # CSL
    ("thesis", "datacite-related", "dissertation"),
    ("Publication", "overton", "report"),                            # Overton document series
    ("Working paper", "overton", "report"),
    ("publication", "scholex", "other"),
    ("dataset", "scholex", "dataset"),
    ("Info not given", "datacite-url", "Info not given"),            # placeholders are left alone
    ("not a doi", "scholex", "not a doi"),
])
def test_normalise_types(value, source, expected):
    """Each source's type name maps to a Crossref type; placeholders stay as they are."""
    df = pd.DataFrame({"pub_type": [value], "source_id": [source]})
    assert normalise_types(df).tolist() == [expected]


def test_crossref_type_is_idempotent():
    """A Crossref type maps to itself."""
    for value in ("journal-article", "posted-content", "report", "other"):
        assert crossref_type(value) == value
