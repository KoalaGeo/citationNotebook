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
| `--out` | `inspect_outputs/datacite_candidates` | where to write the two lists (ignored by git) |

It reads the published files only: no store, no API, and it changes nothing. It prints how many rows each list has.

## `missing_paper_links.csv`

One row per counted link (a citation or supplement, see [Counting rules](../2-specification/counting-rules.md)) that no DataCite source found: no `datacite…` label in the link's `sources`. Those links came from Scholexplorer, Crossref's data citations or Overton.

| Column | Meaning |
| --- | --- |
| `data_centre`, `data_doi`, `dataset_title` | the dataset whose record would change |
| `relatedIdentifier`, `relatedIdentifierType` | the citing work as DataCite takes it: a `DOI`, a `PMID` or a `Handle`, otherwise a `URL` |
| `relationType` | the relation from the dataset's side: `IsCitedBy`, `IsReferencedBy`, `IsSupplementTo` ... |
| `citing_title`, `citing_work_type`, `issued` | from `works.csv`, to check the work |
| `found_by` | the sources that found the link, space separated |
| `source_relations` | the relation each source reported, as JSON |

## `version_groups.csv`

One row per dataset in a group of two or more datasets of one centre whose titles match once version markers (`V2`, `(v1.1)`, `version 3`), years, case and punctuation are taken out. A group may be versions of one product, releases of a series, or neither: a person decides.

| Column | Meaning |
| --- | --- |
| `data_centre`, `group` | the centre and the title the group shares |
| `group_size` | datasets in the group |
| `doi`, `title`, `publication_year`, `registered`, `counted_citations` | the dataset, from `datasets.csv`, in order of registration |
| `previous_doi` | the dataset of the group registered just before it |
| `linked_in_datacite` | `true` when a DataCite source already links it to another dataset of the group |

## Using the lists

They are suggestions: check every row by hand, then update the records through the DataCite REST API or Fabrica, as #16 sets out.

- Papers: add each to the dataset's `relatedIdentifiers` with the `relationType` given, or `IsSupplementTo` when the dataset accompanies the paper.
- True versions: `IsNewVersionOf` and `IsPreviousVersionOf` on both records, and `IsObsoletedBy` and `Obsoletes` where one replaces the other.
- Releases of a series: `IsPartOf` a collection DOI, with `HasPart` on the collection.
- `relatedIdentifiers` is replaced as a whole on update, so read each record first and add to its list. Try the changes on `api.test.datacite.org` first.

The next weekly run picks the new links up as `datacite:metadata`, and they drop off both lists.

## Tests

`tests/test_candidates.py`: which links are listed, the identifier types, the centre filter, title matching and the version groups.
