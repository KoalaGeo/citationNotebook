# function to merge citations from multiple sources

# df_list = [dataCite_df, scholex_df, overton_df] # list of dataframes to merge

import ast
import re
import unicodedata
from datetime import date
from urllib.parse import unquote, urlsplit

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
# A DOI, and the page a publisher URL names after it (".../10.3389/ffgc.2022.880963/full").
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s?#]+", re.IGNORECASE)
_PAGE_SUFFIX = re.compile(r"/(full|abstract|pdf|epdf|fulltext|html|meta|summary|references|figures)$", re.IGNORECASE)
# The same work twice: titles this long or longer are compared (shorter ones say too little).
MIN_TITLE_LENGTH = 20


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
        The comparison key: a bare DOI, also for a publisher's URL with the
        DOI in its path (``https://pubs.acs.org/doi/10.1021/...``);
        ``openaire:``, ``hdl:``, ``pmid:`` or ``pmc:`` and the id; otherwise
        the URL without a trailing slash.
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
    if key.startswith(("http://", "https://")):
        doi = doi_in(normalised)
        if doi:
            return doi
    return key.rstrip("/")


def doi_in(value):
    """The DOI in a DOI, a doi.org URL or a publisher URL, bare and lower case.

    A DOI in a URL's query string (``?doi=...``) is not taken: only its path.

    Args:
        value: Text that may hold a DOI.

    Returns:
        The DOI, without a doubled prefix, trailing punctuation or a page name
        after it (``/full``, ``/abstract`` ...), or None.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if re.match(r"https?://", text, re.IGNORECASE):
        text = urlsplit(text).path
    found = DOI_RE.search(unquote(text))
    if not found:
        return None
    doi = re.split(r"https?:", found.group(0), maxsplit=1, flags=re.IGNORECASE)[0]   # a URL pasted twice
    doi = doi.rstrip(".,;/")
    if doi.endswith(")") and doi.count(")") > doi.count("("):
        doi = doi[:-1]
    return _PAGE_SUFFIX.sub("", normalise_pub_id(doi))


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
        The four-digit year in it, as text; None when it has none, such as
        "Info not given" or "API request failed", so the column only ever
        holds years (it used to copy such text across, and to print each date
        it couldn't read, which filled the notebook with "None").
    """
    if not isinstance(value, str):
        return None
    found = re.search(r"\b(\d{4})\b", value)
    return found.group(1) if found else None


def merge_citation_dfs(df_list):
    """Combine the sources' results, one row per dataset and publication.

    When two rows link the same dataset and publication, a citation or
    supplement wins over any other relation. Scholexplorer often reports a
    pair twice, as "cites" and as "has among top N similar documents"; keeping
    whichever came first meant the similarity row could win, and the filter
    then dropped a real citation. Among rows of the same kind, one with the
    work's DOI wins over one with a publisher's URL holding it.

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
        # Citations first, then DOIs before URLs, keeping the sources' order otherwise.
        not_doi = ~combined_df["pub_doi"].astype(str).str.startswith("10.")
        rank = (~is_counted(combined_df)).astype(int) * 2 + not_doi.astype(int)
        order = rank.sort_values(kind="stable").index
    else:
        order = combined_df.index
    first = ~key.loc[order].duplicated(keep="first")
    deduped_df = combined_df.loc[first[first].index].sort_index()

    return deduped_df


def surnames(authors):
    """The surnames in a list of authors, however the source wrote them.

    Args:
        authors: A list of ``"Family, Given"`` or ``"Given Family"`` strings,
            ``[given, family]`` pairs or ``{"family": ...}`` / ``{"name": ...}``
            dicts; the same list written as text; or a placeholder.

    Returns:
        The surnames, lower case and without accents; empty when there are none.
    """
    if isinstance(authors, str):
        try:
            authors = ast.literal_eval(authors) if authors.strip().startswith("[") else []
        except (ValueError, SyntaxError):
            return set()
    if not isinstance(authors, (list, tuple)):
        return set()
    names = set()
    for author in authors:
        if isinstance(author, dict):
            author = author.get("family") or author.get("name")
        elif isinstance(author, (list, tuple)):
            author = author[-1] if author else None
        if not isinstance(author, str) or not author.strip():
            continue
        family = author.split(",")[0] if "," in author else author.split()[-1]
        family = unicodedata.normalize("NFKD", family).encode("ascii", "ignore").decode().lower()
        family = re.sub(r"[^a-z]", "", family)
        if len(family) > 1:
            names.add(family)
    return names


# Text the sources write in place of a title; never compared.
_NO_TITLE = {"info not given", "no title given", "not a doi", "api request failed", "error occurred"}


def _title_key(title):
    """A title in lower case with punctuation as spaces, to compare titles; empty for a placeholder."""
    if not isinstance(title, str) or title.strip().lower() in _NO_TITLE:
        return ""
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def drop_same_work(df):
    """One citation per work, when a dataset's citations hold the same work twice.

    The same work reaches a dataset under two identifiers: a preprint and the
    article it became (an ESSD discussion paper and the final paper, an
    EGUsphere preprint ...), or a record without a DOI (an OpenAIRE record, a
    repository handle) beside the work's DOI. Two rows for one dataset are the
    same work when their titles match (`MIN_TITLE_LENGTH` characters or more)
    and their authors have a surname in common (or either lists none). The best
    form is kept: a published work's DOI, then a preprint's DOI, then anything
    else. Two published DOIs, or two preprints, are never merged: works can
    share a title (an article and its conference abstract).

    Args:
        df: Merged citations with ``data_doi``, ``pub_doi``, ``pub_title``,
            ``pub_type`` and ``pub_authors``.

    Returns:
        ``(kept, dropped)``: the rows to publish, and the other forms of works
        they hold.
    """
    if df.empty:
        return df, df.iloc[0:0]
    titles = df["pub_title"].map(_title_key)
    is_doi = df["pub_doi"].astype(str).str.startswith("10.")
    preprint = df["pub_type"].astype(str).eq("posted-content")
    rank = (~is_doi).astype(int) * 2 + (is_doi & preprint).astype(int)   # 0 article, 1 preprint, 2 no DOI
    candidates = df.index[titles.str.len() >= MIN_TITLE_LENGTH]
    dropped = set()
    groups = pd.Series(list(zip(df.loc[candidates, "data_doi"].astype(str).str.lower(), titles[candidates])),
                       index=candidates)
    for _, members in groups.groupby(groups).groups.items():
        if len(members) < 2:
            continue
        best = rank[members].min()
        best_rows = [i for i in members if rank[i] == best]
        for i in members:
            if rank[i] == best:
                continue
            mine = surnames(df.at[i, "pub_authors"])
            for j in best_rows:
                theirs = surnames(df.at[j, "pub_authors"])
                if not mine or not theirs or mine & theirs:
                    dropped.add(i)
                    break
    mask = df.index.isin(dropped)
    if dropped:
        print(f"{len(dropped)} citations dropped as another form of a work already cited (a preprint or a record without a DOI)")
    return df[~mask], df[mask]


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
