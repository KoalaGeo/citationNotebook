"""Offline tests for citations_fun.checkResults: a stage never writes empty or much-shrunk results."""
import pandas as pd
import pytest

from citations_fun import checkResults


@pytest.fixture(autouse=True)
def no_accepted_drop(monkeypatch):
    """Each test starts with no drop accepted, whatever the environment says (a full run can set it)."""
    monkeypatch.delenv("CITATIONS_ACCEPT_DROP", raising=False)


def links(n, repeat=1):
    """A stage result with `n` distinct dataset and publication pairs, each repeated `repeat` times."""
    rows = [{"data_doi": "10.5285/d", "pub_doi": f"10.1/{i}"} for i in range(n)] * repeat
    return pd.DataFrame(rows, columns=["data_doi", "pub_doi"])


def test_empty_results_are_refused(tmp_path):
    """No results at all is never written."""
    with pytest.raises(checkResults.ResultRefused, match="no results"):
        checkResults.check_rows(links(0), tmp_path / "missing.csv", "Test")


def test_a_large_drop_is_refused_unless_accepted(tmp_path, monkeypatch):
    """Losing more than 20% of the links is refused, unless accept_drop is set for the run."""
    previous = tmp_path / "previous.csv"
    links(100).to_csv(previous, index=False)
    checkResults.check_rows(links(80), previous, "Test")            # 20% down: fine
    with pytest.raises(checkResults.ResultRefused, match="79 links against 100"):
        checkResults.check_rows(links(79), previous, "Test")
    monkeypatch.setenv("CITATIONS_ACCEPT_DROP", "true")
    checkResults.check_rows(links(10), previous, "Test")


def test_links_are_counted_not_rows(tmp_path):
    """Repeated rows in the previous results don't make a correct result look like a drop."""
    previous = tmp_path / "previous.csv"
    links(100, repeat=5).to_csv(previous, index=False)               # 500 rows, 100 links
    checkResults.check_rows(links(100), previous, "Test")


def test_too_many_failed_requests_are_refused():
    """More than 2% failed requests refuses the results; 2% or fewer is fine."""
    checkResults.check_error_rate(2, 100, "Test")
    with pytest.raises(checkResults.ResultRefused, match="3 of 100 requests failed"):
        checkResults.check_error_rate(3, 100, "Test")


def test_write_stage_results_writes_only_after_the_check(tmp_path):
    """Results are written as CSV and pickle when they pass, and not at all when refused."""
    csv, pkl = tmp_path / "r.csv", tmp_path / "r.pkl"
    checkResults.write_stage_results(links(10), csv, pkl, "Test")
    assert len(pd.read_csv(csv)) == 10 and len(pd.read_pickle(pkl)) == 10
    with pytest.raises(checkResults.ResultRefused):
        checkResults.write_stage_results(links(2), csv, pkl, "Test")
    assert len(pd.read_csv(csv)) == 10


def test_the_published_citations_are_checked_against_last_weeks(tmp_path, monkeypatch):
    """Results/v3 with more than 20% fewer citations than last week's is refused, unless the drop is accepted."""
    previous = tmp_path / "latest_results.csv"
    pd.DataFrame({"data_doi": ["10.5285/a"] * 10, "publication_doi": [f"10.1/{i}" for i in range(10)],
                  "data_title": "x"}).to_csv(previous, index=False)
    smaller = pd.DataFrame({"data_doi": ["10.5285/a"] * 7, "publication_doi": [f"10.1/{i}" for i in range(7)]})
    with pytest.raises(checkResults.ResultRefused, match="7 links against 10"):
        checkResults.check_rows(smaller, previous, "Results/v3", pub_column="publication_doi")
    monkeypatch.setenv("CITATIONS_ACCEPT_DROP", "true")
    checkResults.check_rows(smaller, previous, "Results/v3", pub_column="publication_doi")
    checkResults.check_rows(smaller, tmp_path / "none.csv", "Results/v3", pub_column="publication_doi")
