"""Exclusion rules. Excluded links stay in the results with a reason; nothing is silently dropped.

v3 deleted these rows (recording some in filtered_out_df.csv) and, until
Sept 2026, its pre-dates rule also dropped every row with no publication year
without recording it. Here each rule gives an ``exclusion_reason`` and the link
is published with ``status = excluded``.

Most rules look at one link (`exclusion_reason`). One looks at a dataset's
links together: the same work linked twice, as a preprint and the article it
became, or as a record without a DOI beside the work's DOI (`same_work`).
"""

from __future__ import annotations

import json
import re
import unicodedata

COMMENT_PREFIXES = ("comment on", "reply on", "reply to comment by", "final response", "author response")
REASONS = ("self-link", "comment", "peer-review", "conference-abstract", "gbif-download", "predates-data",
           "same-work")

# Titles shorter than this are too generic to say two works are one.
MIN_TITLE_LENGTH = 20

# EGU General Assembly abstracts are published on EGUsphere as 10.5194/egusphere-egu<year>-<n>.
# Other EGUsphere DOIs (10.5194/egusphere-<year>-<n>) are preprints and are counted like
# any other preprint. v3 excluded every DOI containing "egusphere" as an abstract.
EGU_ABSTRACT_PREFIX = "10.5194/egusphere-egu"


def _year(value) -> int | None:
    """The year at the start of a date.

    Args:
        value: A year or an ISO date (``2021``, ``"2021-03"``, ``"2021-03-04"``).

    Returns:
        The year as an int, or None when there is no year.
    """
    try:
        return int(str(value)[:4])
    except (TypeError, ValueError):
        return None


def exclusion_reason(data_doi: str, citing_id: str, relation_class: str, work: dict | None,
                     dataset_year, tolerance_years: int = 2, use_classes=None) -> str | None:
    """The first exclusion rule a link breaks.

    The rules, in order: the work is the dataset itself (``self-link``); the work
    is a comment or reply (``comment``); it is a peer review (``peer-review``);
    it is an EGU General Assembly abstract (``conference-abstract``); it is a
    GBIF download (``gbif-download``); or, for a link that says the work used the
    dataset, the work was published `tolerance_years` or more before the dataset
    (``predates-data``).

    Args:
        data_doi: The dataset's DOI.
        citing_id: The citing work's normalised identifier.
        relation_class: The link's class, from
            `citations.relations.relation_class`.
        work: The citing work's metadata (``title``, ``work_type``, ``issued``),
            or None when it is unknown.
        dataset_year: The dataset's publication year.
        tolerance_years: The gap, in years, at which a work counts as published
            before the dataset it uses.
        use_classes: Classes the ``predates-data`` rule applies to; defaults to
            `citations.relations.USE_CLASSES`.

    Returns:
        One of `REASONS`, or None when the link is included.
    """
    from .relations import USE_CLASSES

    use_classes = USE_CLASSES if use_classes is None else use_classes
    work = work or {}
    if citing_id == data_doi:
        return "self-link"
    title = (work.get("title") or "").strip().lower()
    if title.startswith(COMMENT_PREFIXES):
        return "comment"
    if (work.get("work_type") or "").lower().startswith("peer-review"):
        return "peer-review"
    if citing_id.lower().startswith(EGU_ABSTRACT_PREFIX):
        return "conference-abstract"
    if citing_id.startswith("10.15468/"):
        return "gbif-download"
    if relation_class in use_classes:
        work_year, data_year = _year(work.get("issued")), _year(dataset_year)
        # A work can't use a dataset published long after it. A year either way is
        # normal (preprints, online-first, data deposited after acceptance), so
        # only a gap of `tolerance_years` or more is excluded.
        if work_year is not None and data_year is not None and data_year - work_year >= tolerance_years:
            return "predates-data"
    return None


def title_key(title) -> str:
    """A title as it is compared: lower case, with punctuation and spacing as single spaces.

    Args:
        title: A work's title, or None.

    Returns:
        The comparison key; empty when there is no title.
    """
    if not isinstance(title, str):
        return ""
    return re.sub(r"[^a-z0-9]+", " ", title.lower()).strip()


def surnames(authors) -> set[str]:
    """The surnames in a work's authors.

    Args:
        authors: The works table's ``authors``: a JSON list (or the list itself)
            of ``{name, given, family, orcid}`` objects. An author with no
            ``family`` is taken from the last word of ``name``, or from the part
            before a comma.

    Returns:
        The surnames, lower case, letters only and without accents; empty when
        there are none.
    """
    if isinstance(authors, str):
        try:
            authors = json.loads(authors) if authors.strip() else []
        except ValueError:
            return set()
    names = set()
    for author in authors if isinstance(authors, list) else []:
        if isinstance(author, dict):
            family = author.get("family") or ""
            if not family.strip():
                name = (author.get("name") or "").strip()
                family = name.split(",")[0] if "," in name else (name.split() or [""])[-1]
        elif isinstance(author, str):
            family = author.split(",")[0] if "," in author else (author.split() or [""])[-1]
        else:
            continue
        family = unicodedata.normalize("NFKD", family).encode("ascii", "ignore").decode().lower()
        family = re.sub(r"[^a-z]", "", family)
        if len(family) > 1:
            names.add(family)
    return names


def _form(citing_id_type: str, work: dict) -> int:
    """How good a form of a work an identifier is, best first.

    Args:
        citing_id_type: The link's ``citing_id_type``.
        work: The citing work's metadata, for its ``work_type``.

    Returns:
        0 for a published work's DOI, 1 for a preprint's DOI
        (``posted-content``), 2 for anything without a DOI.
    """
    if citing_id_type != "doi":
        return 2
    return 1 if (work.get("work_type") or "") == "posted-content" else 0


def same_work(links: list[dict], works: dict) -> dict[int, str]:
    """Links that repeat a work the same dataset already counts under a better identifier.

    The same work reaches a dataset under two identifiers: a preprint and the
    article it became (a Copernicus discussion paper and its final paper, an
    EGUsphere, bioRxiv or Research Square preprint ...), or a record without a
    DOI (an OpenAIRE record, a repository handle or URL) beside the work's DOI.
    Two links of one dataset are the same work when their titles match
    (`title_key`, `MIN_TITLE_LENGTH` characters or more) and their authors have
    a surname in common, or either lists none. The best form is kept: a
    published work's DOI, then a preprint's DOI (``posted-content``), then
    anything else. Two published DOIs, or two preprints, are never merged, as
    different works can share a title (an article and its conference abstract,
    two editions of a report).

    Args:
        links: The merge's links, each with ``data_doi``, ``citing_id``,
            ``citing_id_type`` and ``counted``. Only counted links are compared.
        works: Citing-work metadata by ``citing_id`` (``title``,
            ``work_type``, ``authors``).

    Returns:
        ``{index in links: citing_id of the link it repeats}`` for each link
        to exclude as ``same-work``.
    """
    groups: dict[tuple[str, str], list[int]] = {}
    for i, link in enumerate(links):
        if not link["counted"]:
            continue
        key = title_key((works.get(link["citing_id"]) or {}).get("title"))
        if len(key) >= MIN_TITLE_LENGTH:
            groups.setdefault((link["data_doi"], key), []).append(i)
    repeats = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        form = {i: _form(links[i]["citing_id_type"], works.get(links[i]["citing_id"]) or {}) for i in members}
        best = min(form.values())
        kept = sorted((i for i in members if form[i] == best), key=lambda i: links[i]["citing_id"])
        for i in members:
            if form[i] == best:
                continue
            mine = surnames((works.get(links[i]["citing_id"]) or {}).get("authors"))
            for j in kept:
                theirs = surnames((works.get(links[j]["citing_id"]) or {}).get("authors"))
                if not mine or not theirs or mine & theirs:
                    repeats[i] = links[j]["citing_id"]
                    break
    return repeats
