"""The citations DataCite counts for each dataset, including those recorded with the article as subject.

`getDataCiteCitations_relationTypes` asks the events API for relations such as
``is-referenced-by`` with the *dataset* as subject. Most journal citations are
recorded the other way round: Crossref deposits them from the article's
reference list as "article ``references`` dataset", with the article as
subject. That query never sees them, and they were 99% of the DataCite links
missing from Results/v3 in the 7 October 2026 check.

For every dataset whose DataCite ``citationCount`` is above zero, this reads
the record's ``relationships.citations`` (the exact list behind the count) and
labels each citing work from the dataset's events, turned round to the
dataset's side ("article references dataset" becomes ``is-referenced-by``).
It returns rows in the same form as `getDataCiteCitations_relationTypes`.
"""

from urllib.parse import quote

import pandas as pd

from citations_fun.apiHelpers import RATE_DATACITE, RATE_DATACITE_POLITE, RateLimiter, mailto, map_parallel
from citations_fun.checkResults import check_error_rate

RECORD_URL = "https://api.datacite.org/dois/{doi}"
EVENTS_URL = "https://api.datacite.org/events"

# Event relation types DataCite counts as citations, and each one from the
# dataset's side when the dataset is the event's object.
TURNED_ROUND = {
    "references": "is-referenced-by",
    "cites": "is-cited-by",
    "is-supplemented-by": "is-supplement-to",
    "is-referenced-by": "references",
    "is-cited-by": "cites",
    "is-supplement-to": "is-supplemented-by",
}
INCOMING = {"is-referenced-by", "is-cited-by", "is-supplement-to"}


def _doi(value):
    """A bare lower-case DOI from a DOI or a doi.org URL.

    Args:
        value: For example ``https://doi.org/10.1234/ABC`` or ``10.1234/abc``.

    Returns:
        The DOI, or None when `value` is empty.
    """
    if not value:
        return None
    text = str(value).strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "http://dx.doi.org/"):
        if text.lower().startswith(prefix):
            text = text[len(prefix):]
    return text.lower() or None


def event_labels(session, doi, limiter):
    """How each citing work's link to a dataset is stated in DataCite's events.

    Args:
        session: The requests session.
        doi: The dataset's DOI, lower case.
        limiter: Paces the requests to DataCite's rate limit.

    Returns:
        ``{citing_doi: (relation, source_id)}``, the relation from the
        dataset's side. When a work has several events, an incoming one wins.

    Raises:
        requests.HTTPError: If a page of events cannot be fetched.
    """
    labels, url, params = {}, EVENTS_URL, {"doi": doi, "page[size]": 1000}
    for _ in range(50):
        limiter.wait()
        r = session.get(url, params=params, timeout=60)
        r.raise_for_status()
        page = r.json()
        for event in page.get("data") or []:
            a = event.get("attributes") or {}
            relation = (a.get("relation-type-id") or "").lower()
            if relation not in TURNED_ROUND:
                continue
            subj, obj = _doi(a.get("subj-id")), _doi(a.get("obj-id"))
            if subj == doi and obj:
                other, dataset_side = obj, relation
            elif obj == doi and subj:
                other, dataset_side = subj, TURNED_ROUND[relation]
            else:
                continue
            label = (dataset_side, a.get("source-id") or "datacite")
            if other not in labels or (labels[other][0] not in INCOMING and dataset_side in INCOMING):
                labels[other] = label
        url, params = (page.get("links") or {}).get("next"), None
        if not url or not page.get("data"):
            break
    return labels


def fetch_cited(session, doi, limiter):
    """The links behind one dataset's DataCite ``citationCount``.

    A work DataCite counts but no event states as incoming is kept as
    ``is-cited-by``: DataCite's count is what it is published against.

    Args:
        session: The requests session.
        doi: The dataset's DOI, lower case.
        limiter: Paces the requests to DataCite's rate limit.

    Returns:
        A list of ``[pub_doi, source_id, relation_type, data_doi]`` rows, with
        `pub_doi` as a doi.org URL, as the events query gives it.

    Raises:
        requests.HTTPError: If the record or its events cannot be fetched.
    """
    limiter.wait()
    r = session.get(RECORD_URL.format(doi=quote(doi, safe="/")), timeout=60)
    if r.status_code == 404:
        return []
    r.raise_for_status()
    data = r.json().get("data") or {}
    cited_by = ((data.get("relationships") or {}).get("citations") or {}).get("data") or []
    citing = [d for d in (_doi(item.get("id")) for item in cited_by) if d and d != doi]
    labels = event_labels(session, doi, limiter) if citing else {}
    rows = []
    for citing_doi in citing:
        relation, source_id = labels.get(citing_doi, ("is-cited-by", "datacite"))
        if relation not in INCOMING:
            relation = "is-cited-by"
        rows.append([f"https://doi.org/{citing_doi}", source_id, relation, doi])
    return rows


def getDataCiteCitedBy(nerc_datacite_dois_df, workers=4):
    """The citations DataCite counts, for every dataset with a ``citationCount`` above zero.

    Args:
        nerc_datacite_dois_df: The inventory. Without its ``data_citation_count``
            column (an inventory written before it was added), every dataset is
            checked, which takes longer.
        workers: Parallel requests, within DataCite's rate limit.

    Returns:
        A dataframe with the columns of `getDataCiteCitations_relationTypes`:
        ``pub_doi``, ``source_id``, ``relation_type`` and ``data_doi``.

    Raises:
        citations_fun.checkResults.ResultRefused: If more than 2% of the
            datasets could not be fetched.
    """
    df = nerc_datacite_dois_df
    if "data_citation_count" in df:
        cited = df.loc[pd.to_numeric(df["data_citation_count"], errors="coerce").fillna(0) > 0, "data_doi"]
    else:
        print("The inventory has no data_citation_count yet; checking every dataset.")
        cited = df["data_doi"]
    dois = sorted({str(d).lower() for d in cited.dropna()})
    limiter = RateLimiter(RATE_DATACITE_POLITE if mailto() else RATE_DATACITE)
    print(f"Fetching the citations DataCite counts for {len(dois)} datasets")
    results = map_parallel(lambda session, doi: fetch_cited(session, doi, limiter), dois,
                           workers=workers, progress_every=200, label="datasets")
    errors = [(doi, error) for doi, (_, error) in results.items() if error is not None]
    for doi, error in errors[:5]:
        print(f"{doi}: {error}")
    check_error_rate(len(errors), len(dois), "DataCite citations")
    rows = [row for doi in dois for row in (results[doi][0] or [])]
    print(f"{len(rows)} citations of {len(dois)} datasets")
    return pd.DataFrame(rows, columns=["pub_doi", "source_id", "relation_type", "data_doi"])


def add_cited_by(events_df, cited_by_df):
    """Add the counted citations to the events found by relation type, once each.

    Args:
        events_df: The output of `getDataCiteCitations_relationTypes`.
        cited_by_df: The output of `getDataCiteCitedBy`.

    Returns:
        Both, with a citation already in `events_df` (same dataset and citing
        DOI, in any case) not repeated.
    """
    def keys(df):
        return df["data_doi"].astype(str).str.lower() + "|" + df["pub_doi"].map(_doi).astype(str)

    new = cited_by_df[~keys(cited_by_df).isin(set(keys(events_df)))]
    new = new[~keys(new).duplicated(keep="first")]
    print(f"{len(new)} citations added that the relation-type query did not find")
    return pd.concat([events_df, new], ignore_index=True)
