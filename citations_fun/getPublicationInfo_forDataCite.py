"""Title, authors, date, publisher and type of each publication in the DataCite results.

Three fixes, with the output columns and placeholder values unchanged:

- Each DOI is looked up once, a few at a time within the rate limit. It was
  looked up once per row (16,976 rows for 1,492 DOIs in November 2026), with
  pauses, which took most of the stage's time and repeated rows in the result.
- The date is the date the work was issued (published). It was ``created``,
  the date the DOI was registered, which can be months or years later.
  A full date is still written D/M/YYYY; a year, or a year and month, is
  written ``YYYY`` or ``YYYY-MM`` rather than mis-formatted.
- Metadata is asked for as CSL JSON, which Crossref and DataCite both return.
  It was asked for as ``application/json``, which only Crossref answers: for a
  DataCite DOI, a NERC dataset among them, doi.org sent the landing page, so
  every DataCite-registered work had no title, type, authors or date.
"""

import pandas as pd

from citations_fun.apiHelpers import RATE_DOI_ORG, RATE_DATACITE_POLITE, RateLimiter, mailto, map_parallel
from citations_fun.checkResults import check_error_rate

FAILED = "API request failed"
MISSING = "Info not given"
# The content type both registration agencies return metadata in (CSL JSON).
CSL_JSON = "application/vnd.citationstyles.csl+json"


def format_date(parts):
    """A CSL ``date-parts`` date in the pipeline's format.

    Args:
        parts: For example ``[[2017, 9, 8]]``, ``[[2017, 9]]`` or ``[[2017]]``.

    Returns:
        ``"8/9/2017"`` for a full date (D/M/YYYY, as before), ``"2017-09"``
        or ``"2017"`` for a partial one, or None when there is no date.
    """
    try:
        values = [int(x) for x in parts[0] if x is not None]
    except (TypeError, ValueError, IndexError, KeyError):
        return None
    if len(values) >= 3:
        return f"{values[2]}/{values[1]}/{values[0]}"
    if len(values) == 2:
        return f"{values[0]:04d}-{values[1]:02d}"
    if len(values) == 1:
        return f"{values[0]:04d}"
    return None


def publication_date(data):
    """The date a work was issued, from its CSL JSON.

    Args:
        data: The CSL JSON doi.org returns for the DOI.

    Returns:
        The date, formatted by `format_date`, from ``issued``, else
        ``published-print``, ``published-online``, ``published`` or, last,
        ``created``; ``"Info not given"`` when there is none.
    """
    for key in ("issued", "published-print", "published-online", "published", "created"):
        value = data.get(key)
        if isinstance(value, dict):
            date = format_date(value.get("date-parts"))
            if date:
                return date
    return MISSING


def parse_info(data):
    """Publication info from the CSL JSON doi.org returns.

    Args:
        data: The parsed response, or ``{}`` when it was not JSON.

    Returns:
        ``{pub_title, pub_date, pub_authors, pub_publisher, pub_type}``, with
        ``"Info not given"`` where a value is missing, as before.
    """
    authors = MISSING
    if isinstance(data.get("author"), list):
        try:
            authors = [[a["given"], a["family"]] for a in data["author"]]
        except (KeyError, TypeError):
            authors = data["author"]
    elif data.get("author"):
        authors = data["author"]
    return {
        "pub_title": data.get("title") or MISSING,
        "pub_date": publication_date(data),
        "pub_authors": authors,
        "pub_publisher": data.get("publisher") or MISSING,
        "pub_type": data.get("type") or MISSING,
    }


def fetch_info(session, pubdoi, limiter):
    """Look up one publication by DOI content negotiation, as CSL JSON.

    Args:
        session: The requests session.
        pubdoi: A doi.org URL.
        limiter: Paces the requests.

    Returns:
        The publication info, as `parse_info` gives it.

    Raises:
        requests.RequestException: If the request fails after retries.
    """
    limiter.wait()
    r = session.get(pubdoi, headers={"Accept": CSL_JSON}, timeout=60)
    try:
        data = r.json() if r.status_code == 200 else {}
    except ValueError:
        data = {}
    return parse_info(data if isinstance(data, dict) else {})


def getPublicationInfo(datacite_doi_events_df, workers=4):
    """Add the title, date, authors, publisher and type of each publication.

    Args:
        datacite_doi_events_df: DataCite results with a ``pub_doi`` column of
            doi.org URLs (anything else is "not a doi").
        workers: Parallel requests.

    Returns:
        The dataframe with ``pub_title``, ``pub_date``, ``pub_authors``,
        ``pub_publisher`` and ``pub_type`` added, and ``pub_doi`` without its
        doi.org prefix.

    Raises:
        citations_fun.checkResults.ResultRefused: If more than 2% of the
            lookups failed, rather than writing "API request failed" into the
            results.
    """
    pub_dois = datacite_doi_events_df["pub_doi"].dropna().unique()
    to_fetch = [d for d in pub_dois if str(d).startswith("https://doi.org/")]
    limiter = RateLimiter(RATE_DATACITE_POLITE if mailto() else RATE_DOI_ORG)
    print(f"{len(datacite_doi_events_df)} rows, {len(to_fetch)} DOIs to look up")
    results = map_parallel(lambda session, doi: fetch_info(session, doi, limiter), to_fetch,
                           workers=workers, progress_every=250, label="DOIs")

    errors = 0
    pub_info = []
    for pubdoi in pub_dois:
        if pubdoi in results:
            info, error = results[pubdoi]
            if error is not None:
                errors += 1
                print(f"[Error] Failed to fetch {pubdoi}: {error}")
                # Says so in the text columns, as before; a date column holds a date or v3's
                # "Info not given" (it said "API request failed", which reached publicationYear).
                info = {k: FAILED for k in ("pub_title", "pub_authors", "pub_publisher", "pub_type")}
                info["pub_date"] = MISSING
        else:
            info = {"pub_title": "not a doi", "pub_date": MISSING, "pub_authors": "not a doi",
                    "pub_publisher": "not a doi", "pub_type": "not a doi"}
        pub_info.append({"pub_doi": pubdoi, **info})
    check_error_rate(errors, len(to_fetch), "DataCite publication info")

    merged_df = datacite_doi_events_df.merge(
        pd.DataFrame(pub_info, columns=["pub_doi", "pub_title", "pub_date", "pub_authors", "pub_publisher", "pub_type"]),
        on="pub_doi",
        how="left",
        suffixes=("", "_pubInfo"),  # to disambiguate duplicate column names like 'publisher'
    )

    # remove leading url bit from pub_doi if present
    merged_df["pub_doi"] = merged_df["pub_doi"].str.replace("https://doi.org/", "", regex=False)

    print("Done!")
    return merged_df
