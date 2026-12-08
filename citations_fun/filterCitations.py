import pandas as pd

from citations_fun.mergeCitations import drop_same_work
from citations_fun.relationClasses import NERC_PREFIX, is_counted

# A publication this many years or more older than the dataset is excluded.
PREDATES_TOLERANCE_YEARS = 2


def filterCitations(nerc_citations_df):
    """
    Remove citations we don't want to surface, returning (kept_df, filtered_out_df).

    Fixes vs the previous version:
      * The kept frame is now carried forward through every step. Previously the
        peer-review step recomputed `nerc_citations_df_filtered` from the ORIGINAL
        input, silently undoing the comment/reply title filter.
      * Years are coerced with pd.to_numeric(errors="coerce"); rows whose
        publication year can't be parsed (None / "Info not given" / "API request
        failed") now end up NaN and are KEPT, instead of being silently dropped
        from both the kept and filtered-out frames (a likely contributor to
        "missing citations", issue #11). A non-numeric value also no longer
        crashes .astype("float").
      * .str accessors use na=False so NaN titles/types/DOIs don't raise.
    """
    df = nerc_citations_df.copy()
    filtered_out_parts = []

    # Not a citation: similarity recommendations, versions and parts,
    # documentation, and relations where the dataset is the one citing or
    # derived. Only citations and supplements of the dataset are counted, by any
    # work, another NERC dataset included (see citations_fun/relationClasses.py);
    # every link was.
    not_citation = ~is_counted(df)
    filtered_out_parts.append(df[not_citation])
    df = df[~not_citation]

    # Datasets no longer in the inventory: no data centre or title to publish them
    # under (they were written to the CSV, but left out of the JSON).
    not_in_inventory = df["data_title"].isna()
    filtered_out_parts.append(df[not_in_inventory])
    df = df[~not_in_inventory]

    # 0. Self-links: the "citing" work is the dataset itself.
    is_self = df["pub_doi"].astype(str).str.lower() == df["data_doi"].astype(str).str.lower()
    filtered_out_parts.append(df[is_self])
    df = df[~is_self]

    # 1. Comments / replies on pre-prints (by title prefix, in any case; it was
    #    case sensitive, so "Final response" and "Author response" got through).
    title_filters = ("comment on", "reply on", "reply to comment by", "final response", "author response")
    is_comment = df["pub_title"].astype(str).str.strip().str.lower().str.startswith(title_filters)
    filtered_out_parts.append(df[is_comment])
    df = df[~is_comment]

    # 2. Peer-review publication type.
    is_peer_review = df["pub_type"].str.startswith("peer-review", na=False)
    filtered_out_parts.append(df[is_peer_review])
    df = df[~is_peer_review]

    # 3. Unwanted publication DOIs:
    #    "10.5194/egusphere-egu..." -> EGU General Assembly abstracts. Other EGUsphere
    #    DOIs (10.5194/egusphere-2023-1156) are preprints and are kept, like any other
    #    preprint; every "egusphere" DOI used to be excluded as an abstract.
    #    "10.15468" -> GBIF dataset downloads.
    #    (The dots are escaped so they match a literal dot, not any character.)
    pub_doi_pattern = "|".join((r"10\.5194/egusphere-egu", r"10\.15468"))
    is_excluded_doi = df["pub_doi"].str.contains(pub_doi_pattern, case=False, na=False, regex=True)
    filtered_out_parts.append(df[is_excluded_doi])
    df = df[~is_excluded_doi]

    # 4. The publication must not pre-date the data it cites.
    #    A year either way is normal (preprints, online-first articles, data
    #    deposited after acceptance), so only a gap of PREDATES_TOLERANCE_YEARS or
    #    more is excluded; any earlier year used to be.
    #    Coerce both years to numeric; unparseable -> NaN. NaN comparisons are
    #    False, so rows with an unknown year are kept (not dropped).
    #    Another NERC dataset is not checked, as in v4: its year is when it was
    #    first published, and a data centre can add a citation to its record
    #    later (a dataset that keeps growing, a new version under the same DOI).
    pub_year = pd.to_numeric(df["publicationYear"], errors="coerce")
    data_year = pd.to_numeric(df["data_publication_year"], errors="coerce")
    nerc_dataset = df["pub_doi"].astype(str).str.lower().str.startswith(NERC_PREFIX)
    predates_data = ((data_year - pub_year) >= PREDATES_TOLERANCE_YEARS) & ~nerc_dataset
    filtered_out_parts.append(df[predates_data])
    df = df[~predates_data]

    # 5. The same work twice for one dataset: a preprint beside the article it
    #    became, or a record without a DOI (OpenAIRE, a handle) beside the work's
    #    DOI. The best form is kept (mergeCitations.drop_same_work).
    df, same_work = drop_same_work(df)
    filtered_out_parts.append(same_work)

    filtered_out_df = (pd.concat(filtered_out_parts, ignore_index=True)
                       if filtered_out_parts else df.iloc[0:0].copy())

    return (df, filtered_out_df)