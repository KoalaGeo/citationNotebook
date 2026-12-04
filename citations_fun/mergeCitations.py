# function to merge citations from multiple sources

# df_list = [dataCite_df, scholex_df, overton_df] # list of dataframes to merge

import re
from datetime import date

import pandas as pd

# One or more doi.org prefixes (Overton has written "https://dx.doi.org/https://doi.org/10...").
_DOI_URL = re.compile(r"^((https?://)?(dx\.)?doi\.org/)+", re.IGNORECASE)


def normalise_pub_id(value):
    """A publication identifier in one form, so the same work from two sources is one citation.

    DOIs are case-insensitive, and sources write them with and without a
    doi.org prefix; de-duplicating on the raw string kept each spelling as a
    separate citation.

    Args:
        value: A DOI, a doi.org URL, or another identifier such as a URL.

    Returns:
        A DOI bare and lower case (``10.1002/2015gl065750``); anything else
        stripped of surrounding space and otherwise unchanged (see `pub_key`
        for comparing URLs).
    """
    if not isinstance(value, str):
        return value
    text = _DOI_URL.sub("", value.strip())
    return text.lower() if text.startswith("10.") else text


def pub_key(value):
    """The key two identifiers are compared on: normalised, then lower case.

    Lower case for URLs too: sources disagree on the case of the same page's
    URL (DataCite lower-cases them, Overton doesn't).

    Args:
        value: A publication identifier.

    Returns:
        The comparison key.
    """
    normalised = normalise_pub_id(value)
    return normalised.lower() if isinstance(normalised, str) else normalised


def merge_citation_dfs(df_list):
    """Combine the sources' results, one row per dataset and publication.

    Args:
        df_list: The sources' dataframes, in order of preference: when two
            sources found the same citation, the first one's row is kept.

    Returns:
        The combined rows, with ``data_doi`` lower case and ``pub_doi``
        normalised by `normalise_pub_id`, one per dataset and `pub_key`.
    """
    combined_df = pd.concat(df_list, ignore_index=True)
    combined_df["data_doi"] = combined_df["data_doi"].astype(str).str.strip().str.lower()
    combined_df["pub_doi"] = combined_df["pub_doi"].map(normalise_pub_id)

    key = combined_df["data_doi"] + "|" + combined_df["pub_doi"].map(pub_key).astype(str)
    deduped_df = combined_df[~key.duplicated(keep="first")]

    return deduped_df


def carry_date_added(new_df, old_results, today=None):
    """Keep each citation's date_added from last week's results; new ones get today's date.

    The key is the normalised dataset and publication identifier, so a citation
    whose DOI is now written in lower case keeps its date.

    Args:
        new_df: This week's citations, with ``data_doi`` and ``publication_doi``.
        old_results: Last week's Results/v3/latest_results.csv.
        today: The date for new citations, ``YYYY-MM-DD``; today when None.

    Returns:
        `new_df` with a ``date_added`` column.
    """
    def keys(data_dois, pub_dois):
        return data_dois.astype(str).str.strip().str.lower() + "|" + pub_dois.map(pub_key).astype(str)

    old = old_results.assign(_key=keys(old_results["data_doi"], old_results["publication_doi"]))
    date_map = old.drop_duplicates(subset="_key").set_index("_key")["date_added"]
    new_df = new_df.copy()
    new_df["date_added"] = keys(new_df["data_doi"], new_df["publication_doi"]).map(date_map).values
    new_df["date_added"] = new_df["date_added"].fillna(today or str(date.today()))
    return new_df


def fill_missing_citations(df):
    """Give a citation with no citation string a link to the work instead.

    Some works have nothing to build a citation from (often a web page a data
    centre linked to), and their citation string was left empty.

    Args:
        df: Citations with ``pub_doi`` and ``pub_citation_str``.

    Returns:
        `df` with each empty ``pub_citation_str`` set to the work's link: its
        doi.org URL, or its own URL.
    """
    df = df.copy()
    empty = df["pub_citation_str"].isna() | (df["pub_citation_str"].astype(str).str.strip() == "")
    links = df["pub_doi"].map(lambda x: f"https://doi.org/{x}" if str(x).startswith("10.") else x)
    df.loc[empty, "pub_citation_str"] = links[empty]
    print(f"{int(empty.sum())} citations with no citation string get a link to the work")
    return df
