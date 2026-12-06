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

The mappings (which sources DataCite already has, identifier types, relation
types, what to take out of titles) are in `citations/candidates.yml`; pass a
copy with `--config` to change them. Reading them needs PyYAML
(`pip install -e ".[candidates]"`).

Both lists are suggestions: check each one before changing a DataCite record.
This reads the published `Results/v4` files only and calls no API.

    python -m citations.candidates --centre NGDC
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from fnmatch import fnmatchcase
from functools import lru_cache
from importlib import resources
from pathlib import Path

from .ids import work_url
from .publish import write_csv

MISSING_COLUMNS = ["data_centre", "data_doi", "dataset_title", "relatedIdentifier", "relatedIdentifierType",
                   "relationType", "citing_title", "citing_work_type", "issued", "found_by", "source_relations"]
VERSION_COLUMNS = ["data_centre", "group", "group_size", "doi", "title", "publication_year", "registered",
                   "counted_citations", "previous_doi", "linked_in_datacite"]

SECTIONS = ("datacite_sources", "identifier_types", "relation_types", "title_ignore")
VALUE_FORMS = ("bare", "url")
# The prefixes `ids.normalise_id` gives PubMed, PubMed Central and Handle identifiers.
_ID_PREFIX = re.compile(r"^(?:pmid|pmc|hdl):")


@dataclass(frozen=True)
class Mappings:
    """How published links become rows of the candidate lists, from `candidates.yml`.

    Attributes:
        datacite_sources: Shell-style patterns of source labels whose links
            DataCite already has (`datacite`, `datacite:*`).
        identifier_types: Identifier type (`doi`, `pmid` ...) to
            `(relatedIdentifierType, value form)`; the value form is `bare` or
            `url`.
        relation_types: The link's dataset-side relation to the `relationType`
            to add, or to None to leave such links out.
        title_ignore: Patterns taken out of titles before comparing them.
    """

    datacite_sources: tuple[str, ...]
    identifier_types: dict[str, tuple[str, str]]
    relation_types: dict[str, str | None]
    title_ignore: tuple[re.Pattern, ...]


def _read_yaml(text: str, where: str) -> dict:
    """Parse a mappings file.

    Args:
        text: The file's contents.
        where: The file's name, for messages.

    Returns:
        The top-level mapping; empty for an empty file.

    Raises:
        ImportError: PyYAML isn't installed.
        ValueError: The file isn't YAML, or its top level isn't a mapping.
    """
    try:
        import yaml
    except ImportError:
        raise ImportError('Reading the mappings needs PyYAML: pip install -e ".[candidates]"') from None
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as error:
        raise ValueError(f"{where} is not valid YAML: {error}") from None
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"{where}: expected settings (name: value), not {type(data).__name__}")
    return data


def _parse(data: dict, where: str) -> dict:
    """Check the sections of a mappings file and convert them.

    Args:
        data: The file's top-level mapping.
        where: The file's name, for messages.

    Returns:
        The sections given, as `Mappings` field values.

    Raises:
        ValueError: A section is unknown or its value has the wrong form.
    """
    unknown = sorted(set(data) - set(SECTIONS))
    if unknown:
        raise ValueError(f"{where}: unknown setting {', '.join(unknown)}; expected {', '.join(SECTIONS)}")

    def fail(section, expected):
        """Raise a ValueError naming the section and the form it needs."""
        raise ValueError(f"{where}: {section} must be {expected}")

    def is_str_list(value):
        """Whether a value is a list of strings."""
        return isinstance(value, list) and all(isinstance(v, str) for v in value)

    fields = {}
    if "datacite_sources" in data:
        if not is_str_list(data["datacite_sources"]):
            fail("datacite_sources", "a list of source labels or patterns")
        fields["datacite_sources"] = tuple(data["datacite_sources"])
    if "identifier_types" in data:
        types = data["identifier_types"]
        if not isinstance(types, dict) or not all(
                isinstance(v, dict) and set(v) == {"type", "value"} and isinstance(v["type"], str)
                and v["value"] in VALUE_FORMS for v in types.values()):
            fail("identifier_types", "identifier type: {type: <relatedIdentifierType>, value: bare or url}")
        fields["identifier_types"] = {str(k): (v["type"], v["value"]) for k, v in types.items()}
    if "relation_types" in data:
        relations = data["relation_types"]
        if not isinstance(relations, dict) or not all(v is None or isinstance(v, str) for v in relations.values()):
            fail("relation_types", "relation: relationType, or relation: ~ to leave it out")
        fields["relation_types"] = {str(k): v for k, v in relations.items()}
    if "title_ignore" in data:
        if not is_str_list(data["title_ignore"]):
            fail("title_ignore", "a list of regular expressions")
        patterns = []
        for pattern in data["title_ignore"]:
            try:
                patterns.append(re.compile(pattern, re.IGNORECASE))
            except re.error as error:
                raise ValueError(f"{where}: title_ignore {pattern!r} is not a regular expression: {error}") from None
        fields["title_ignore"] = tuple(patterns)
    return fields


@lru_cache(maxsize=1)
def default_mappings() -> Mappings:
    """The mappings in `citations/candidates.yml`, read once.

    Returns:
        The default mappings.

    Raises:
        ImportError: PyYAML isn't installed.
        ValueError: The packaged file is incomplete or malformed.
    """
    text = resources.files(__package__).joinpath("candidates.yml").read_text(encoding="utf-8")
    fields = _parse(_read_yaml(text, "candidates.yml"), "candidates.yml")
    missing = [s for s in SECTIONS if s not in fields]
    if missing:
        raise ValueError(f"candidates.yml: missing {', '.join(missing)}")
    return Mappings(**fields)


def load_mappings(path: Path | None = None) -> Mappings:
    """The mappings from a file, with the defaults for any section it leaves out.

    Args:
        path: A copy of `candidates.yml`; the defaults when None.

    Returns:
        The mappings.

    Raises:
        ImportError: PyYAML isn't installed.
        OSError: The file can't be read.
        ValueError: The file isn't YAML, or a section is unknown or malformed.
    """
    defaults = default_mappings()
    if path is None:
        return defaults
    fields = _parse(_read_yaml(Path(path).read_text(encoding="utf-8"), str(path)), str(path))
    return Mappings(**{**defaults.__dict__, **fields})


def read_csv(path: Path) -> list[dict]:
    """Rows of a published CSV file.

    Args:
        path: The file.

    Returns:
        One dict per row, keyed by column name.
    """
    with open(path, encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def found_by_datacite(sources: list[str], mappings: Mappings) -> bool:
    """Whether any of a link's sources is one whose links DataCite already has.

    Args:
        sources: The link's source labels.
        mappings: The mappings, for `datacite_sources`.

    Returns:
        True when a label matches one of the `datacite_sources` patterns.
    """
    return any(fnmatchcase(s, pattern) for s in sources for pattern in mappings.datacite_sources)


def related_identifier(citing_id: str, citing_id_type: str, mappings: Mappings | None = None) -> tuple[str, str]:
    """A citing work's identifier as a DataCite related identifier.

    Args:
        citing_id: The identifier as published (`10.1234/abc`, `pmid:123` ...).
        citing_id_type: `doi`, `url`, `pmid`, `pmc` or `handle`.
        mappings: The mappings, for `identifier_types`; the defaults when None.

    Returns:
        `(relatedIdentifier, relatedIdentifierType)`. A `bare` value drops the
        pipeline's `pmid:`, `pmc:` or `hdl:` prefix; a `url` value is a
        resolvable link. An identifier type with no mapping is written as a URL.
    """
    mappings = mappings or default_mappings()
    kind, form = mappings.identifier_types.get(citing_id_type, ("URL", "url"))
    if form == "url":
        return work_url(citing_id, citing_id_type), kind
    return _ID_PREFIX.sub("", citing_id), kind


def missing_paper_links(datasets: list[dict], links: list[dict], works: list[dict],
                        centre: str | None = None, mappings: Mappings | None = None) -> list[dict]:
    """Counted citations that DataCite doesn't know about.

    A citation is missing from DataCite when none of the sources that found it
    matches `datacite_sources` (`datacite`, `datacite:crossref`,
    `datacite:metadata` ...). Its `relationType` comes from the link's
    relation from the dataset's side (`IsCitedBy`, `IsReferencedBy`,
    `IsSupplementTo` ...) through `relation_types`.

    Args:
        datasets: Rows of `datasets.csv`.
        links: Rows of `links.csv`.
        works: Rows of `works.csv`.
        centre: Only this data centre's datasets (`NGDC`, `EIDC` ...); every
            centre when None.
        mappings: The mappings; the defaults when None.

    Returns:
        One row per missing citation, with the `MISSING_COLUMNS` keys, sorted
        by data centre, dataset and citing work. Links whose relation maps to
        nothing are left out.
    """
    mappings = mappings or default_mappings()
    titles = {d["doi"]: d["title"] for d in datasets}
    work_by_id = {w["citing_id"]: w for w in works}
    rows = []
    for link in links:
        if link["counted"] != "true" or (centre and link["data_centre"] != centre):
            continue
        sources = json.loads(link["sources"])
        relation = mappings.relation_types.get(link["relation_type"], link["relation_type"])
        if not relation or found_by_datacite(sources, mappings):
            continue
        identifier, kind = related_identifier(link["citing_id"], link["citing_id_type"], mappings)
        work = work_by_id.get(link["citing_id"], {})
        rows.append({
            "data_centre": link["data_centre"],
            "data_doi": link["data_doi"],
            "dataset_title": titles.get(link["data_doi"], ""),
            "relatedIdentifier": identifier,
            "relatedIdentifierType": kind,
            "relationType": relation,
            "citing_title": work.get("title", ""),
            "citing_work_type": work.get("work_type", ""),
            "issued": work.get("issued", ""),
            "found_by": " ".join(sources),
            "source_relations": link["source_relations"],
        })
    return sorted(rows, key=lambda r: (r["data_centre"], r["data_doi"], r["relatedIdentifier"]))


def title_stem(title: str | None, mappings: Mappings | None = None) -> str:
    """A title with the `title_ignore` patterns, case and punctuation taken out, to compare titles.

    Args:
        title: A dataset title.
        mappings: The mappings, for `title_ignore`; the defaults when None.

    Returns:
        For example `"biosphere isotope domains gb interactive website"` for
        "Biosphere Isotope Domains GB (V2): Interactive Website" with the
        default patterns; `""` for no title.
    """
    if not title:
        return ""
    text = title.lower()
    for pattern in (mappings or default_mappings()).title_ignore:
        text = pattern.sub(" ", text)
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def version_groups(datasets: list[dict], links: list[dict], centre: str | None = None,
                   mappings: Mappings | None = None) -> list[dict]:
    """Datasets of one data centre whose titles match once versions and years are taken out.

    Each group may be versions of one product (to link with `IsNewVersionOf` /
    `IsPreviousVersionOf`) or releases of a series (to put under a collection
    with `IsPartOf`), or neither: a person decides. Datasets with no title are
    left out.

    Args:
        datasets: Rows of `datasets.csv`.
        links: Rows of `links.csv`, to tell which datasets are already linked.
        centre: Only this data centre; every centre when None.
        mappings: The mappings, for `title_ignore` and `datacite_sources`; the
            defaults when None.

    Returns:
        One row per dataset in a group of two or more, with the
        `VERSION_COLUMNS` keys. `previous_doi` is the dataset of the group
        registered just before it; `linked_in_datacite` is whether DataCite
        already links it to another dataset of the group.
    """
    mappings = mappings or default_mappings()
    groups = defaultdict(list)
    for d in datasets:
        stem = title_stem(d["title"], mappings)
        if stem and d["data_centre"] and (not centre or d["data_centre"] == centre):
            groups[(d["data_centre"], stem)].append(d)
    linked = defaultdict(set)
    for link in links:
        if found_by_datacite(json.loads(link["sources"]), mappings):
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
        The exit code: 0, or 2 when the mappings can't be read.
    """
    parser = argparse.ArgumentParser(prog="python -m citations.candidates", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--results", type=Path, default=Path("Results"), help="results folder (default Results)")
    parser.add_argument("--centre", help="one data centre, e.g. NGDC (default: every centre)")
    parser.add_argument("--config", type=Path,
                        help="a copy of citations/candidates.yml with other mappings (default: that file)")
    parser.add_argument("--out", type=Path, default=Path("inspect_outputs/datacite_candidates"),
                        help="where to write the lists (default inspect_outputs/datacite_candidates)")
    args = parser.parse_args(argv)

    try:
        mappings = load_mappings(args.config)
    except (ImportError, OSError, ValueError) as error:
        print(f"Can't read the mappings: {error}", file=sys.stderr)
        return 2

    v4 = args.results / "v4"
    datasets, links, works = (read_csv(v4 / name) for name in ("datasets.csv", "links.csv", "works.csv"))
    missing = missing_paper_links(datasets, links, works, args.centre, mappings)
    versions = version_groups(datasets, links, args.centre, mappings)
    write_csv(args.out / "missing_paper_links.csv", MISSING_COLUMNS, missing)
    write_csv(args.out / "version_groups.csv", VERSION_COLUMNS, versions)
    print(f"{len(missing)} citations missing from DataCite, on {len({r['data_doi'] for r in missing})} datasets: "
          f"{args.out / 'missing_paper_links.csv'}")
    print(f"{len(versions)} datasets in {len({(r['data_centre'], r['group']) for r in versions})} possible version "
          f"groups: {args.out / 'version_groups.csv'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
