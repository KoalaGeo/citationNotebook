"""Checks a stage runs before writing its results, so a failed harvest is never committed.

Each stage used to write whatever it produced and its Action committed it.
A harvest that failed part-way therefore went out as if it had found nothing:
the Scholexplorer results were empty from 21 January to 29 September 2026,
and Results/v3 was published without them all that time. Now a stage raises
instead of writing a result that is empty, has too many failed requests, or
has lost a large share of its rows. The notebook fails, the Action commits
nothing, and the merge keeps using the previous results.
"""

import os

import pandas as pd

MAX_ROW_DROP = 0.20     # a stage losing more than this share of its rows is refused
MAX_ERROR_RATE = 0.02   # a stage with more than this share of failed requests is refused


class ResultRefused(RuntimeError):
    """The stage's results look broken, so they were not written."""


def _accept_drop():
    """Whether a real drop has been accepted for this run.

    Returns:
        True when ``CITATIONS_ACCEPT_DROP`` is ``true`` (set by the Action's
        ``accept_drop`` input).
    """
    return os.environ.get("CITATIONS_ACCEPT_DROP", "").strip().lower() == "true"


def _refuse(message):
    """Annotate the Action's run with the reason and raise.

    Args:
        message: Why the results were refused.

    Raises:
        ResultRefused: Always.
    """
    print(f"::error::{message}")
    raise ResultRefused(message)


def check_error_rate(errors, total, name):
    """Refuse results when too many of a stage's requests failed.

    Args:
        errors: Requests that failed after retries.
        total: Requests made.
        name: The stage, for the message.

    Raises:
        ResultRefused: If more than `MAX_ERROR_RATE` of the requests failed.
    """
    if total and errors / total > MAX_ERROR_RATE:
        _refuse(f"{name}: {errors} of {total} requests failed ({errors / total:.1%}); "
                "not writing results. The previous results are kept.")


def count_links(df, pub_column="pub_doi"):
    """How many distinct dataset and publication pairs a result holds.

    Rows are not counted: the DataCite results used to repeat each row once
    per other row with the same publication, so row counts said little.

    Args:
        df: A stage's results, with ``data_doi`` and `pub_column` columns.
        pub_column: The publication's column: ``pub_doi`` in a stage's
            results, ``publication_doi`` in Results/v3.

    Returns:
        The number of distinct pairs, ignoring case.
    """
    if df.empty:
        return 0
    key = df["data_doi"].astype(str).str.lower() + "|" + df[pub_column].astype(str).str.lower()
    return key.nunique()


def check_rows(new_df, previous_path, name, pub_column="pub_doi"):
    """Refuse results that are empty, or much smaller than the last committed ones.

    Args:
        new_df: The stage's new results.
        previous_path: The CSV the stage last committed.
        name: The stage, for the message.
        pub_column: The publication's column, as in `count_links`.

    Raises:
        ResultRefused: If `new_df` is empty, or has more than `MAX_ROW_DROP`
            fewer dataset and publication pairs than the previous results,
            unless the drop has been accepted with ``CITATIONS_ACCEPT_DROP=true``.
    """
    rows = count_links(new_df, pub_column)
    try:
        previous = count_links(pd.read_csv(previous_path, usecols=["data_doi", pub_column], dtype=str), pub_column)
    except (OSError, ValueError, pd.errors.EmptyDataError):
        previous = 0
    if rows == 0:
        _refuse(f"{name}: no results; not writing them. The previous results ({previous} links) are kept.")
    if previous and rows < previous * (1 - MAX_ROW_DROP):
        message = (f"{name}: {rows} links against {previous} last time "
                   f"(a drop of more than {MAX_ROW_DROP:.0%})")
        if _accept_drop():
            print(f"::warning::{message}, accepted with accept_drop.")
            return
        _refuse(f"{message}; not writing them. If the drop is real (as on the first run after a change to "
                "what is counted), run the Action by hand with accept_drop ticked.")
    print(f"{name}: {rows} links (previously {previous}).")


def write_stage_results(df, csv_path, pkl_path, name):
    """Check a stage's results, then write them as CSV and pickle.

    Args:
        df: The stage's results.
        csv_path: The CSV to write; also the previous results it is checked against.
        pkl_path: The pickle the merge stage reads.
        name: The stage, for the messages.

    Raises:
        ResultRefused: If `check_rows` refuses the results. Nothing is written.
    """
    check_rows(df, csv_path, name)
    df.to_csv(csv_path, index=False)
    df.to_pickle(pkl_path)
