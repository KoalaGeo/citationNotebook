---
title: DataCite candidate lists
status: current
updated: 2026-12-06
---

# DataCite candidate lists

> Two lists, made from the published results, of links a data centre could add to its DataCite records: papers DataCite doesn't know cite a dataset, and datasets that look like versions of one product. For a person to review before a one-off update. `citations/candidates.py`.

## Why

A dataset's DataCite record can list the papers it supports and its other versions (`relatedIdentifiers`). DataCite counts citations from those links, and everyone who reads DataCite sees them, not only this pipeline. Some centres add them and some don't: NGDC has none, which is part of why its datasets show so few citations ([KoalaGeo/citationNotebook#16](https://github.com/KoalaGeo/citationNotebook/issues/16)). The pipeline already finds many of the missing links from the other sources, so its results are a starting list.

## Running it

```
python -m citations.candidates --centre NGDC
```

| Option | Default | |
| --- | --- | --- |
| `--results` | `Results` | the results folder; the lists are made from `v4/datasets.csv`, `links.csv` and `works.csv` |
| `--centre` | every centre | one data centre: `NGDC`, `EIDC`, `CEDA`, `BODC` or `PDC` |
| `--config` | `citations/candidates.yml` | a changed copy of the [mappings](#mappings) |
| `--out` | `inspect_outputs/datacite_candidates` | where to write the two lists (ignored by git) |

It reads the published files only: no store, no API, and it changes nothing. It prints how many rows each list has. It needs PyYAML, to read the mappings: `pip install -e ".[candidates]"` (the `test` extra includes it).

A mistake in the mappings (an unknown section, a value of the wrong form, a regular expression that doesn't compile) stops it with exit code 2 and a message saying what is wrong, before anything is written.

## `missing_paper_links.csv`

One row per counted link (a citation or supplement, see [Counting rules](../2-specification/counting-rules.md)) that no DataCite source found: no label in the link's `sources` matches `datacite_sources`. With the default mappings, those links came from Scholexplorer, Crossref's data citations or Overton.

| Column | Meaning |
| --- | --- |
| `data_centre`, `data_doi`, `dataset_title` | the dataset whose record would change |
| `relatedIdentifier`, `relatedIdentifierType` | the citing work as DataCite takes it, through `identifier_types`: by default a `DOI`, a `PMID` or a `Handle`, otherwise a `URL` |
| `relationType` | the link's relation from the dataset's side (`IsCitedBy`, `IsReferencedBy`, `IsSupplementTo` ...), through `relation_types` |
| `citing_title`, `citing_work_type`, `issued` | from `works.csv`, to check the work |
| `found_by` | the sources that found the link, space separated |
| `source_relations` | the relation each source reported, as JSON |

## `version_groups.csv`

One row per dataset in a group of two or more datasets of one centre whose titles match once the `title_ignore` patterns (by default version markers such as `V2`, `(v1.1)` and `version 3`, and years), case and punctuation are taken out. A group may be versions of one product, releases of a series, or neither: a person decides.

| Column | Meaning |
| --- | --- |
| `data_centre`, `group` | the centre and the title the group shares |
| `group_size` | datasets in the group |
| `doi`, `title`, `publication_year`, `registered`, `counted_citations` | the dataset, from `datasets.csv`, in order of registration |
| `previous_doi` | the dataset of the group registered just before it |
| `linked_in_datacite` | `true` when a DataCite source (`datacite_sources`) already links it to another dataset of the group |

## Mappings

`citations/candidates.yml` holds the choices the lists depend on. To change them, copy the file, edit the copy and pass it with `--config`. A section in the copy replaces that whole section; a section left out keeps the defaults.

| Section | Default | Decides |
| --- | --- | --- |
| `datacite_sources` | `datacite`, `datacite:*` | the source labels whose links DataCite already has; shell-style patterns |
| `identifier_types` | `doi` → DOI, `pmid` → PMID, `handle` → Handle (all `bare`); `pmc`, `url` → URL (`url`) | each identifier type's `relatedIdentifierType`, and its value: `bare` drops the pipeline's `pmid:`, `pmc:` or `hdl:` prefix, `url` gives a resolvable link. A type not listed is written as a URL. |
| `relation_types` | each counted relation to itself | the `relationType` to add for each dataset-side relation. A relation not listed is added as it is; one mapped to `~` is left out of the list. |
| `title_ignore` | version markers, years | regular expressions (case ignored) taken out of titles before comparing them |

For example, to add every citation as `IsReferencedBy`, and write supplements the way data centres usually do (`dataset IsSupplementTo article`):

```yaml
relation_types:
  IsCitedBy: IsReferencedBy
  IsSupplementedBy: IsSupplementTo
```

## Using the lists

They are suggestions: check every row by hand, then update the records through the DataCite REST API or Fabrica, as #16 sets out.

- Papers: add each to the dataset's `relatedIdentifiers` with the `relationType` given, or `IsSupplementTo` when the dataset accompanies the paper.
- True versions: `IsNewVersionOf` and `IsPreviousVersionOf` on both records, and `IsObsoletedBy` and `Obsoletes` where one replaces the other.
- Releases of a series: `IsPartOf` a collection DOI, with `HasPart` on the collection.
- `relatedIdentifiers` is replaced as a whole on update, so read each record first and add to its list. Try the changes on `api.test.datacite.org` first.

The next weekly run picks the new links up as `datacite:metadata`, and they drop off both lists.

## Tests

`tests/test_candidates.py`: which links are listed, the identifier types, the centre filter, title matching, the version groups, the mappings file and its errors.
