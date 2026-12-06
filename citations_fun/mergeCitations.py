# function to merge citations from multiple sources

# df_list = [dataCite_df, scholex_df, overton_df] # list of dataframes to merge

import re
from datetime import date
from urllib.parse import unquote

import pandas as pd

from citations_fun.relationClasses import is_counted

# One or more doi.org prefixes (Overton has written "https://dx.doi.org/https://doi.org/10...").
_DOI_URL = re.compile(r"^((https?://)?(dx\.)?doi\.org/)+", re.IGNORECASE)
# A DOI prefix written in front of another DOI, as some DataCite relations have
# it ("10.1016/10.1111/jbi.13501").
_DOUBLED_PREFIX = re.compile(r"^10\.\d{4,9}/(?=10\.\d{4,9}/)")
# An OpenAIRE record id, as Scholexplorer gives it for a work with no DOI
# ("50|od_______322::d804413855f54c89ec3a9754ef2a0097"), and its page.
_OPENAIRE_ID = re.compile(r"^(?:\d+\|)?([0-9a-z_]{12}::[0-9a-f]{32})$", re.IGNORECASE)
OPENAIRE_URL = "https://explore.openaire.eu/search/result?id={}"

# The forms a key ignores, so one work written two ways is one citation.
_OPENAIRE_IN_URL = re.compile(r"^https?://explore\.openaire\.eu/.*[?&]id=(?:\d+\|)?([0-9a-z_]{12}::[0-9a-f]{32})")
_HANDLE_URL = re.compile(r"^https?://(?:www\.)?hdl\.handle\.net/(?:hdl:)?(.+?)/?$")
_PUBMED_URL = re.compile(r"^https?://(?:www\.)?(?:pubmed\.ncbi\.nlm\.nih\.gov|ncbi\.nlm\.nih\.gov/pubmed)/(\d+)/?$")
_PMC_URL = re.compile(r"^https?://(?:www\.)?(?:ncbi\.nlm\.nih\.gov/pmc/articles|pmc\.ncbi\.nlm\.nih\.gov/articles)/(pmc\d+)/?$")
# Bare handles and PMIDs, as Scholexplorer rows were written before they became links.
_BARE_HANDLE = re.compile(r"^(?:hdl:)?(\d+(?:\.\d+)*/\S+)$")
_BARE_PMID = re.compile(r"^(?:pmid:)?(\d{1,9})$")
_BARE_PMC = re.compile(r"^(?:pmc:)?(pmc\d+)$")


def normalise_pub_id(value):
    """A publication identifier in one form, so the same work from two sources is one citation.

    DOIs are case-insensitive, and sources write them with and without a
    doi.org prefix; de-duplicating on the raw string kept each spelling as a
    separate citation. Some DataCite relations write a DOI prefix in front of
    the DOI ("10.1016/10.1111/jbi.13501"), which counted the work twice. A raw
    OpenAIRE id is not a link anyone can follow, so it becomes its OpenAIRE page.

    Args:
        value: A DOI, a doi.org URL, an OpenAIRE id, or another identifier
            such as a URL.

    Returns:
        A DOI bare and lower case (``10.1002/2015gl065750``), without a doubled
        prefix; an OpenAIRE id as its explore.openaire.eu page; anything else
        stripped of surrounding space and otherwise unchanged (see `pub_key`
        for comparing URLs).
    """
    if not isinstance(value, str):
        return value
    text = _DOI_URL.sub("", value.strip())
    if text.startswith("10."):
        while _DOUBLED_PREFIX.match(text):
            text = _DOUBLED_PREFIX.sub("", text, count=1)
        return text.lower()
    openaire = _OPENAIRE_ID.match(text)
    if openaire:
        return OPENAIRE_URL.format(openaire.group(1))
    return text


def pub_key(value):
    """The key two identifiers are compared on: normalised, then lower case, without the forms of a link.

    Lower case for URLs too: sources disagree on the case of the same page's
    URL (DataCite lower-cases them, Overton doesn't). A URL with and without a
    trailing slash is one page. An OpenAIRE page, a handle, a PMID and a PMC id
    compare on the id alone, however they are written, so last week's raw
    OpenAIRE ids, bare handles and bare PMIDs match this week's links to them
    (and keep their date_added).

    Args:
        value: A publication identifier.

    Returns:
        The comparison key: a bare DOI; ``openaire:``, ``hdl:``, ``pmid:`` or
        ``pmc:`` and the id; otherwise the URL without a trailing slash.
    """
    normalised = normalise_pub_id(value)
    if not isinstance(normalised, str):
        return normalised
    key = normalised.lower()
    if key.startswith("10."):
        return key
    for pattern, scheme in ((_OPENAIRE_IN_URL, "openaire"), (_HANDLE_URL, "hdl"), (_PUBMED_URL, "pmid"),
                            (_PMC_URL, "pmc"), (_BARE_PMID, "pmid"), (_BARE_PMC, "pmc"), (_BARE_HANDLE, "hdl")):
        found = pattern.match(unquote(key))
        if found:
            return f"{scheme}:{found.group(1)}"
    return key.rstrip("/")


def clean_pub_date(value):
    """A publication date as the source gave it, or None when it gave none.

    Sources say "no date" in their own ways: Overton gives ``False``,
    Scholexplorer ``None``. ``False`` was published as the text "False".

    Args:
        value: The source's date.

    Returns:
        The date as text, trimmed; None for ``False``, ``None``, NaN or an
        empty value.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text if text and text.lower() not in ("false", "none", "nan") else None


def pub_year(value):
    """The year of a publication date, for the ``publicationYear`` column.

    Args:
        value: A date: ``D/M/YYYY``, ``YYYY-MM-DD``, ``YYYY-MM`` or ``YYYY``.

    Returns:
        The year as text; None for "Info not given" or no date. It used to
        print each date it couldn't read, which filled the notebook with "None".
    """
    if not isinstance(value, str) or value == "Info not given":
        return None
    parts = value.split("/")
    return parts[2] if len(parts) > 2 else value.split("-")[0]


def merge_citation_dfs(df_list):
    """Combine the sources' results, one row per dataset and publication.

    When two rows link the same dataset and publication, a citation or
    supplement wins over any other relation. Scholexplorer often reports a
    pair twice, as "cites" and as "has among top N similar documents"; keeping
    whichever came first meant the similarity row could win, and the filter
    then dropped a real citation.

    Args:
        df_list: The sources' dataframes, in order of preference: among rows
            of the same kind (both citations, or both not), the first one's row
            is kept.

    Returns:
        The combined rows, in their original order, with ``data_doi`` lower
        case, ``pub_doi`` normalised by `normalise_pub_id` and ``pub_date``
        cleaned by `clean_pub_date`, one per dataset and `pub_key`.
    """
    combined_df = pd.concat(df_list, ignore_index=True)
    combined_df["data_doi"] = combined_df["data_doi"].astype(str).str.strip().str.lower()
    combined_df["pub_doi"] = combined_df["pub_doi"].map(normalise_pub_id)
    if "pub_date" in combined_df:
        combined_df["pub_date"] = combined_df["pub_date"].map(clean_pub_date).astype(object)

    key = combined_df["data_doi"] + "|" + combined_df["pub_doi"].map(pub_key).astype(str)
    if {"relation_type", "source_id"} <= set(combined_df.columns):
        # Citations first, keeping the sources' order otherwise.
        rank = (~is_counted(combined_df)).astype(int)
        order = rank.sort_values(kind="stable").index
    else:
        order = combined_df.index
    first = ~key.loc[order].duplicated(keep="first")
    deduped_df = combined_df.loc[first[first].index].sort_index()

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
