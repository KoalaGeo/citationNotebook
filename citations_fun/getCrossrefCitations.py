"""Crossref data citations: the links Crossref members deposit between their articles and datasets.

A fourth source, from Crossref's data-citations endpoint (a beta), which the
v4 pipeline has harvested since October 2026. On 6 December it gave about 300
counted citations that DataCite, Scholexplorer and Overton didn't have.

One request per dataset, following the endpoint's cursor, within Crossref's
rate limit for list queries. Crossref states each link with the article as
subject and the dataset as object; it is turned round to the dataset's side,
as the other sources' relations are. A relation the endpoint names that isn't
known is left out and counted, rather than guessed. The citing works' titles,
authors and dates come from doi.org, as for the DataCite stage.
"""

import re
from collections import Counter

import pandas as pd

from citations_fun.apiHelpers import RATE_CROSSREF_LIST, RATE_CROSSREF_LIST_POLITE, RateLimiter, mailto, map_parallel
from citations_fun.checkResults import check_error_rate, write_stage_results
from citations_fun.getPublicationInfo_forDataCite import getPublicationInfo
from citations_fun.mergeCitations import normalise_pub_id
from citations_fun.relationClasses import INVERSE, canonical

DATACITATIONS_URL = "https://api.crossref.org/beta/datacitations/"
SOURCE_ID = "crossref-datacitations"   # citation_event_source in Results/v3

# Crossref's relation names (article as subject, dataset as object), from the dataset's side.
RELATIONS = {
    "references": "is-referenced-by",
    "cites": "is-cited-by",
    "based-on-data": "is-referenced-by",
    "is_part_of": "is-supplement-to",       # the dataset is part of the article's supplement
    "is-part-of": "is-supplement-to",
    "is_supplemented_by": "is-supplement-to",
    "is-supplemented-by": "is-supplement-to",
    "has_supplement": "is-supplement-to",
}


def _kebab(relation):
    """A DataCite relation name in kebab case (``IsReferencedBy`` becomes ``is-referenced-by``)."""
    return re.sub(r"(?<!^)(?=[A-Z])", "-", relation).lower()


def map_relation(raw):
    """A Crossref data-citation relation, as it applies to the dataset.

    Args:
        raw: The relation as Crossref gave it, for example ``"references"`` or
            ``"is_supplemented_by"``.

    Returns:
        The dataset-side relation in kebab case (``is-referenced-by``), or None
        when it is unknown.
    """
    if not raw:
        return None
    key = str(raw).strip().lower()
    if key in RELATIONS:
        return RELATIONS[key]
    stated = canonical(key.replace("_", "-"))
    turned = INVERSE.get(stated) if stated else None
    return _kebab(turned) if turned else None


def fetch_links(session, doi, limiter, contact=None, unknown=None):
    """Every Crossref data citation of one dataset, following the cursor.

    Args:
        session: The requests session.
        doi: The dataset's DOI, lower case.
        limiter: Paces the requests to Crossref's rate limit.
        contact: The contact email for Crossref's polite pool, or None.
        unknown: A Counter of the relations left out because they are unknown.

    Returns:
        A list of ``[pub_doi, source_id, relation_type, data_doi]`` rows, with
        `pub_doi` as a doi.org URL, as `getPublicationInfo` takes it.

    Raises:
        requests.HTTPError: If a page cannot be fetched.
    """
    params = {"object-id": doi}
    if contact:
        params["mailto"] = contact
    url, rows, seen, total = DATACITATIONS_URL, [], set(), None
    for _ in range(50):
        limiter.wait()
        r = session.get(url, params=params, timeout=60)
        if r.status_code == 404:
            break
        r.raise_for_status()
        message = (r.json() or {}).get("message") or {}
        total = message.get("total-results", total)
        items = message.get("items") or []
        for item in items:
            subject = normalise_pub_id((item.get("subject") or {}).get("id"))
            obj = normalise_pub_id((item.get("object") or {}).get("id"))
            other = obj if isinstance(subject, str) and subject.lower() == doi else subject
            if not isinstance(other, str) or not other or other.lower() == doi:
                continue
            relation = map_relation(item.get("relation"))
            if relation is None:
                if unknown is not None:
                    unknown[str(item.get("relation"))] += 1
                continue
            pub = f"https://doi.org/{other}" if other.startswith("10.") else other
            rows.append([pub, SOURCE_ID, relation, doi])
        nxt = message.get("next-page")
        if not items or not nxt or nxt in seen or (total is not None and len(rows) >= total):
            break
        seen.add(nxt)
        if str(nxt).startswith("http"):   # the next page as a URL, or as a cursor
            url, params = nxt, None
        else:
            params = {**params, "cursor": nxt}
    return rows


def getCrossrefCitations(nerc_datacite_dois_df, workers=None):
    """Crossref's data citations of every dataset in the inventory.

    Args:
        nerc_datacite_dois_df: The inventory, with ``data_doi``.
        workers: Parallel requests; by default 3 with a contact email
            (``CITATIONS_MAILTO``) and 1 without, as Crossref allows.

    Returns:
        A dataframe with the columns of `getDataCiteCitations_relationTypes`:
        ``pub_doi``, ``source_id``, ``relation_type`` and ``data_doi``.

    Raises:
        citations_fun.checkResults.ResultRefused: If more than 2% of the
            datasets could not be fetched.
    """
    contact = mailto()
    dois = sorted({str(d).lower() for d in nerc_datacite_dois_df["data_doi"].dropna()})
    limiter = RateLimiter(RATE_CROSSREF_LIST_POLITE if contact else RATE_CROSSREF_LIST)
    unknown = Counter()
    print(f"Fetching Crossref's data citations of {len(dois)} datasets")
    results = map_parallel(lambda session, doi: fetch_links(session, doi, limiter, contact, unknown), dois,
                           workers=workers or (3 if contact else 1), progress_every=500, label="datasets")
    errors = [(doi, error) for doi, (_, error) in results.items() if error is not None]
    for doi, error in errors[:5]:
        print(f"{doi}: {error}")
    if unknown:
        print(f"Relations left out as unknown: {dict(unknown)}")
    check_error_rate(len(errors), len(dois), "Crossref data citations")
    rows = [row for doi in dois for row in (results[doi][0] or [])]
    print(f"{len(rows)} data citations of {len(dois)} datasets")
    return pd.DataFrame(rows, columns=["pub_doi", "source_id", "relation_type", "data_doi"])


def processCrossrefResults(links_df, nerc_datacite_dois_df,
                           csv_path="Results/intermediate_data/latest_results_crossref.csv",
                           pkl_path="Results/intermediate_data/latest_results_crossref.pkl"):
    """Add the datasets' and citing works' details, then check and write the stage's results.

    Args:
        links_df: The output of `getCrossrefCitations`.
        nerc_datacite_dois_df: The inventory.
        csv_path: The CSV to write, and the previous results it is checked against.
        pkl_path: The pickle the merge stage reads.

    Returns:
        The results, in the columns every source stage writes.

    Raises:
        citations_fun.checkResults.ResultRefused: If the results are empty, or
            have lost more than 20% of their links (see `checkResults`).
    """
    inventory = nerc_datacite_dois_df.assign(data_doi=nerc_datacite_dois_df["data_doi"].str.lower())
    merged = links_df.merge(inventory, on="data_doi", how="left")
    merged = merged[["data_doi", "data_publisher", "data_title", "data_publication_year", "data_authors",
                     "relation_type", "pub_doi", "source_id"]]
    with_info = getPublicationInfo(merged)
    results = with_info[[
        "data_doi", "data_publisher", "data_title", "data_publication_year", "data_authors",
        "relation_type", "pub_doi", "pub_title", "pub_date", "pub_authors", "pub_type", "pub_publisher", "source_id",
    ]].sort_values(by=["data_doi", "pub_doi"]).reset_index(drop=True)
    write_stage_results(results, csv_path, pkl_path, "Crossref data citations")
    return results
