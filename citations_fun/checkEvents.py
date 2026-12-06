"""Drop DataCite events whose link is no longer in DataCite's records.

The DataCite stage asks the events API for events with a NERC dataset as
subject ("dataset is-referenced-by article"). DataCite makes these events from
the links in a record's metadata (`relatedIdentifiers`), but it doesn't delete
them when the record changes. So a link a data centre replaced (a discussion
paper by the final paper, a manuscript URL by the article's DOI) or removed
because it was wrong stayed in the results, counted as a citation, although
DataCite's own citationCount no longer counts it.

An event is kept when its link is still stated somewhere current:

- in the dataset's own related identifiers (kept by the inventory stage);
- in the related identifiers of the other record, when that is a NERC dataset
  ("B references A" in B's record gives DataCite's event "A is-referenced-by B");
- in the dataset's citation list, the links behind its citationCount
  (`getDataCiteCitedBy`).

Identifiers are compared generously, on every form a work might be written in
(a doi.org URL or a bare DOI, in any case; a publisher URL holding the DOI; a
URL with or without its scheme, ``www.``, a trailing slash or percent-encoding). Keeping an old
event by mistake costs one wrong citation; dropping a current one loses a real
citation.
"""

import re
from urllib.parse import unquote

import pandas as pd

from citations_fun.mergeCitations import doi_in, pub_key

_SCHEME = re.compile(r"^https?://(www\.)?", re.IGNORECASE)


def link_keys(value):
    """Every key a work's identifier is compared on.

    Args:
        value: A DOI, a doi.org URL, or another URL or identifier.

    Returns:
        A set of keys: `mergeCitations.pub_key`, the same without the URL's
        scheme or ``www.``, both also percent-decoded, and the DOI in it, if
        any (`mergeCitations.doi_in`). Empty for no value.
    """
    if not isinstance(value, str) or not value.strip():
        return set()
    key = pub_key(value)
    keys = {key, _SCHEME.sub("", key).rstrip("/")}
    keys |= {unquote(k) for k in keys}   # DataCite's events percent-encode a record's URLs
    doi = doi_in(value)
    if doi:
        keys.add(doi)
    return keys


def drop_stale_events(events_df, inventory_df, cited_by_df=None):
    """The events whose link is still in DataCite's records.

    Args:
        events_df: The output of `getDataCiteCitations_relationTypes`, with
            ``data_doi`` and ``pub_doi``.
        inventory_df: The inventory (`nerc_datacite_dois.json`), with
            ``data_doi`` and ``data_related_identifiers`` (``[relationType,
            relatedIdentifier]`` pairs).
        cited_by_df: The output of `getDataCiteCitedBy`, or None.

    Returns:
        `events_df` without the events no current record states. Events for
        datasets no longer in the inventory are kept; the merge filters them
        out. When the inventory has no related identifiers at all (written
        before they were kept, or an API change), nothing is dropped.
    """
    if events_df.empty:
        return events_df
    related = inventory_df.get("data_related_identifiers")
    if related is None or not any(isinstance(pairs, list) and pairs for pairs in related):
        print("The inventory has no related identifiers: not checking DataCite events against the records.")
        return events_df

    stated = set()
    for doi, pairs in zip(inventory_df["data_doi"].str.lower(), related):
        for pair in pairs if isinstance(pairs, list) else []:
            target = pair[1] if len(pair) > 1 else None
            for key in link_keys(target):
                stated.add((doi, key))          # the dataset's record states the link ...
            target_doi = doi_in(target)
            if target_doi:
                stated.add((target_doi, doi))   # ... and so does the other dataset's, turned round
    if cited_by_df is not None and not cited_by_df.empty:
        for doi, pub in zip(cited_by_df["data_doi"].astype(str).str.lower(), cited_by_df["pub_doi"]):
            for key in link_keys(pub):
                stated.add((doi, key))

    in_inventory = set(inventory_df["data_doi"].str.lower())
    data_dois = events_df["data_doi"].astype(str).str.strip().str.lower()
    keep = [doi not in in_inventory or any((doi, key) in stated for key in link_keys(pub))
            for doi, pub in zip(data_dois, events_df["pub_doi"])]
    keep = pd.Series(keep, index=events_df.index)
    dropped = events_df[~keep]
    print(f"{len(dropped)} of {len(events_df)} DataCite events dropped: their link is no longer in DataCite's records")
    for _, row in dropped.head(10).iterrows():
        print(f"    {row['data_doi']} {row.get('relation_type', '')} {row['pub_doi']}")
    return events_df[keep]
