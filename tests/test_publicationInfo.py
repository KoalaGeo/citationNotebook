"""Offline tests for citations_fun.getPublicationInfo_forDataCite: one lookup per DOI, issued dates."""
import pandas as pd
import pytest

from citations_fun import getPublicationInfo_forDataCite as info
from citations_fun.checkResults import ResultRefused


@pytest.mark.parametrize("parts, expected", [
    ([[2017, 9, 8]], "8/9/2017"),      # a full date keeps the D/M/YYYY format
    ([[2017, 9]], "2017-09"),
    ([[2017]], "2017"),
    ([[]], None),
    (None, None),
])
def test_format_date(parts, expected):
    """Full dates stay D/M/YYYY; partial dates are written as far as they are known."""
    assert info.format_date(parts) == expected


def test_the_issued_date_is_used_not_the_registration_date():
    """`issued` wins over `created` (the DOI registration date); `created` is the last resort."""
    data = {"issued": {"date-parts": [[2015, 3]]}, "created": {"date-parts": [[2019, 1, 2]]}}
    assert info.publication_date(data) == "2015-03"
    assert info.publication_date({"created": {"date-parts": [[2019, 1, 2]]}}) == "2/1/2019"
    assert info.publication_date({}) == "Info not given"


def test_parse_info_keeps_the_placeholders():
    """Missing values are still "Info not given", and authors are [given, family] pairs."""
    parsed = info.parse_info({"title": "A paper", "author": [{"given": "Ann", "family": "Smith"}]})
    assert parsed == {"pub_title": "A paper", "pub_date": "Info not given", "pub_authors": [["Ann", "Smith"]],
                      "pub_publisher": "Info not given", "pub_type": "Info not given"}


def test_metadata_is_asked_for_as_csl_json_so_datacite_works_have_it():
    """The lookup asks for CSL JSON, which DataCite answers too, so a NERC dataset gets its title, type and year."""
    class Response:
        status_code = 200

        def json(self):
            return {"type": "dataset", "title": "Sea ice thickness from upward-looking sonar",
                    "issued": {"date-parts": [[2021]]}, "author": [{"given": "Ann", "family": "Smith"}],
                    "publisher": "NERC EDS UK Polar Data Centre"}

    class Session:
        def get(self, url, headers=None, timeout=None):
            self.headers = headers
            return Response()

    class Limiter:
        def wait(self):
            pass

    session = Session()
    parsed = info.fetch_info(session, "https://doi.org/10.5285/abc", Limiter())
    assert session.headers == {"Accept": "application/vnd.citationstyles.csl+json"}
    assert parsed == {"pub_title": "Sea ice thickness from upward-looking sonar", "pub_date": "2021",
                      "pub_authors": [["Ann", "Smith"]], "pub_publisher": "NERC EDS UK Polar Data Centre",
                      "pub_type": "dataset"}


def test_each_doi_is_looked_up_once_and_rows_are_not_repeated(monkeypatch):
    """Three rows sharing a DOI cost one lookup and stay three rows; a URL is 'not a doi'."""
    looked_up = []

    def fake_map(fn, items, **kw):
        looked_up.extend(items)
        return {i: ({"pub_title": "T", "pub_date": "2020", "pub_authors": [], "pub_publisher": "P",
                     "pub_type": "journal-article"}, None) for i in items}

    monkeypatch.setattr(info, "map_parallel", fake_map)
    df = pd.DataFrame({"data_doi": ["10.5285/a", "10.5285/b", "10.5285/c", "10.5285/a"],
                       "pub_doi": ["https://doi.org/10.1/x"] * 3 + ["https://example.org/page"]})
    out = info.getPublicationInfo(df)
    assert looked_up == ["https://doi.org/10.1/x"]
    assert len(out) == 4 and out["pub_doi"].tolist()[:3] == ["10.1/x"] * 3
    assert out.loc[3, "pub_title"] == "not a doi"


def test_many_failed_lookups_refuse_the_results(monkeypatch):
    """When lookups fail, the stage raises rather than writing "API request failed" everywhere."""
    monkeypatch.setattr(info, "map_parallel", lambda fn, items, **kw: {i: (None, OSError("down")) for i in items})
    df = pd.DataFrame({"data_doi": ["10.5285/a"], "pub_doi": ["https://doi.org/10.1/x"]})
    with pytest.raises(ResultRefused):
        info.getPublicationInfo(df)


def test_a_failed_lookup_has_no_date(monkeypatch):
    """A lookup that fails (under the error limit) says so in the title and so on, but its date is "Info not given"."""
    def fake_map(fn, items, **kw):
        return {i: (None, OSError("down")) if i.endswith("/bad") else
                ({"pub_title": "T", "pub_date": "2020", "pub_authors": [], "pub_publisher": "P", "pub_type": "journal-article"}, None)
                for i in items}
    monkeypatch.setattr(info, "map_parallel", fake_map)
    dois = ["https://doi.org/10.1/bad"] + [f"https://doi.org/10.1/{i}" for i in range(60)]
    out = info.getPublicationInfo(pd.DataFrame({"data_doi": ["10.5285/a"] * len(dois), "pub_doi": dois}))
    failed = out[out["pub_doi"] == "10.1/bad"].iloc[0]
    assert failed["pub_title"] == "API request failed" and failed["pub_date"] == "Info not given"
