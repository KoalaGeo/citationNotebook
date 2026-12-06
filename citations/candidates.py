"""Candidate links to add to the data centres' DataCite records, for a person to review.

A dataset's DataCite record can list the papers it supports and its other
versions (`relatedIdentifiers`). DataCite counts citations from those links,
and every DataCite user (DataCite Commons, other harvesters) sees them. Some
data centres record few or none (see KoalaGeo/citationNotebook#16). This
writes two lists from the published results, to start a one-off update:

- `missing_paper_links.csv`: counted citations that Scholexplorer, Crossref's
  data citations or Overton found but DataCite doesn't know about, each with
  the `relatedIdentifier`, `relatedIdentifierType` and `relationType` to add.
- `version_groups.csv`: datasets whose titles match once version numbers and
  years are taken out, which may be versions or releases of one product.

Both are suggestions: check each one before changing a DataCite record. This
reads the published `Results/v4` files only and calls no API.

    python -m citations.candidates --centre NGDC
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

from .ids import work_url
from .publish import write_csv

MISSING_COLUMNS = ["data_centre", "data_doi", "dataset_title", "relatedIdentifier", "relatedIdentifierType",
                   "relationType", "citing_title", "citing_work_type", "issued", "found_by", "source_relations"]
VERSION_COLUMNS = ["data_centre", "group", "group_size", "doi", "title", "publication_year", "registered",
                   "counted_citations", "previous_doi", "linked_in_datacite"]

# A version marker ("V2", "(v1.1)", "version 3") or a year, taken out of a title to compare it.
_VERSION = re.compile(r"\(?\b(?:v|ver|version)\s*\.?\s*\d+(?:\.\d+)*\)?", re.IGNORECASE)
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")


def read_csv(path: Path) -> list[dict]:
    """Rows of a published CSV file.

    Args:
        path: The file.

    Returns:
        One dict per row, keyed by column name.
    """
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def related_identifier(citing_id: str, citing_id_type: str) -> tuple[str, str]:
    """A citing work's identifier as a DataCite related identifier.

    Args:
        citing_id: The identifier as published (`10.1234/abc`, `pmid:123` ...).
        citing_id_type: `doi`, `url`, `pmid`, `pmc` or `handle`.

    Returns:
        `(relatedIdentifier, relatedIdentifierType)`: a DOI, PMID or Handle
        as such, anything else (a PubMed Central id, a URL) as a URL.
    """
    bare = citing_id.split(":", 1)[1] if citing_id_type in ("pmid", "pmc", "handle") and ":" in citing_id else citing_id
    if citing_id_type == "doi":
        return citing_id, "DOI"
    if citing_id_type == "pmid":
        return bare, "PMID"
    if citing_id_type == "handle":
        return bare, "Handle"
    return work_url(citing_id, citing_id_type), "URL"


def missing_paper_links(datasets: list[dict], links: list[dict], works: list[dict],
                        centre: str | None = None) -> list[dict]:
    """Counted citations that DataCite doesn't know about.

    A citation is missing from DataCite when no `datacite` label is among the
    sources that found it (`datacite`, `datacite:crossref`,
    `datacite:metadata` ...). Its `relationType` is the link's relation from
    the dataset's side, as a dataset's `relatedIdentifiers` state it
    (`IsCitedBy`, `IsReferencedBy`, `IsSupplementTo` ...).

    Args:
        datasets: Rows of `datasets.csv`.
        links: Rows of `links.csv`.
        works: Rows of `works.csv`.
        centre: Only this data centre's datasets (`NGDC`, `EIDC` ...); every
            centre when None.

    Returns:
        One row per missing citation, with the `MISSING_COLUMNS` keys, sorted
        by data centre, dataset and citing work.
    """
    titles = {d["doi"]: d["title"] for d in datasets}
    work_by_id = {w["citing_id"]: w for w in works}
    rows = []
    for link in links:
        if link["counted"] != "true" or (centre and link["data_centre"] != centre):
            continue
        sources = json.loads(link["sources"])
        if any(s == "datacite" or s.startswith("datacite:") for s in sources):
            continue
        identifier, kind = related_identifier(link["citing_id"], link["citing_id_type"])
        work = work_by_id.get(link["citing_id"], {})
        rows.append({
            "data_centre": link["data_centre"],
            "data_doi": link["data_doi"],
            "dataset_title": titles.get(link["data_doi"], ""),
            "relatedIdentifier": identifier,
            "relatedIdentifierType": kind,
            "relationType": link["relation_type"],
            "citing_title": work.get("title", ""),
            "citing_work_type": work.get("work_type", ""),
            "issued": work.get("issued", ""),
            "found_by": " ".join(sources),
            "source_relations": link["source_relations"],
        })
    return sorted(rows, key=lambda r: (r["data_centre"], r["data_doi"], r["relatedIdentifier"]))


def title_stem(title: str | None) -> str:
    """A title with version markers, years, case and punctuation taken out, to compare titles.

    Args:
        title: A dataset title.

    Returns:
        For example `"biosphere isotope domains gb interactive website"` for
        "Biosphere Isotope Domains GB (V2): Interactive Website"; `""` for no
        title.
    """
    if not title:
        return ""
    text = _YEAR.sub(" ", _VERSION.sub(" ", title.lower()))
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def version_groups(datasets: list[dict], links: list[dict], centre: str | None = None) -> list[dict]:
    """Datasets of one data centre whose titles match once versions and years are taken out.

    Each group may be versions of one product (to link with `IsNewVersionOf` /
    `IsPreviousVersionOf`) or releases of a series (to put under a collection
    with `IsPartOf`), or neither: a person decides. Datasets with no title are
    left out.

    Args:
        datasets: Rows of `datasets.csv`.
        links: Rows of `links.csv`, to tell which datasets are already linked.
        centre: Only this data centre; every centre when None.

    Returns:
        One row per dataset in a group of two or more, with the
        `VERSION_COLUMNS` keys. `previous_doi` is the dataset of the group
        registered just before it; `linked_in_datacite` is whether DataCite
        already links it to another dataset of the group.
    """
    groups = defaultdict(list)
    for d in datasets:
        stem = title_stem(d["title"])
        if stem and d["data_centre"] and (not centre or d["data_centre"] == centre):
            groups[(d["data_centre"], stem)].append(d)
    linked = defaultdict(set)
    for link in links:
        if any(s == "datacite" or s.startswith("datacite:") for s in json.loads(link["sources"])):
            linked[link["data_doi"]].add(link["citing_id"])
            linked[link["citing_id"]].add(link["data_doi"])

    rows = []
    for (data_centre, stem), members in sorted(groups.items()):
        if len(members) < 2:
            continue
        members = sorted(members, key=lambda d: (d["registered"], d["doi"]))
        dois = {d["doi"] for d in members}
        for i, d in enumerate(members):
            rows.append({
                "data_centre": data_centre,
                "group": stem,
                "group_size": len(members),
                "doi": d["doi"],
                "title": d["title"],
                "publication_year": d["publication_year"],
                "registered": d["registered"],
                "counted_citations": d["counted_citations"],
                "previous_doi": members[i - 1]["doi"] if i else "",
                "linked_in_datacite": "true" if linked[d["doi"]] & (dois - {d["doi"]}) else "false",
            })
    return rows


def main(argv: list[str] | None = None) -> int:
    """Write both candidate lists.

    Args:
        argv: The arguments, without the program name; `sys.argv[1:]` when None.

    Returns:
        The exit code, 0.
    """
    parser = argparse.ArgumentParser(prog="python -m citations.candidates", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", type=Path, default=Path("Results"), help="results folder (default Results)")
    parser.add_argument("--centre", help="one data centre, e.g. NGDC (default: every centre)")
    parser.add_argument("--out", type=Path, default=Path("inspect_outputs/datacite_candidates"),
                        help="where to write the lists (default inspect_outputs/datacite_candidates)")
    args = parser.parse_args(argv)

    v4 = args.results / "v4"
    datasets, links, works = (read_csv(v4 / name) for name in ("datasets.csv", "links.csv", "works.csv"))
    missing = missing_paper_links(datasets, links, works, args.centre)
    versions = version_groups(datasets, links, args.centre)
    write_csv(args.out / "missing_paper_links.csv", MISSING_COLUMNS, missing)
    write_csv(args.out / "version_groups.csv", VERSION_COLUMNS, versions)
    print(f"{len(missing)} citations missing from DataCite, on {len({r['data_doi'] for r in missing})} datasets: "
          f"{args.out / 'missing_paper_links.csv'}")
    print(f"{len(versions)} datasets in {len({(r['data_centre'], r['group']) for r in versions})} possible version "
          f"groups: {args.out / 'version_groups.csv'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
