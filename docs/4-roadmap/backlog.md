---
title: Backlog
status: current
updated: 2026-12-08
---

# Backlog

> Planned and possible work, highest priority first.

| # | Item | Priority | Status |
| --- | --- | --- | --- |
| 1 | Link a retitled preprint to its article with Crossref's `is-preprint-of` | Medium | 💡 |
| 2 | Move the EDS citation API to `Results/v4`, then retire `Results/v3` | High | 📋 |
| 3 | Rotate the old Overton API key | High | 📋 |
| 4 | Merge version DOIs of one Zenodo or figshare record | Low | 💡 |
| 5 | Fewer Scholexplorer requests | Low | 💡 |
| 6 | Publish these docs as a site | Low | 💡 |
| 7 | Remove the unused `PublishBlocked` exception | Low | 📋 |

Status: 📋 planned, 💡 idea.

## 1. Link a retitled preprint to its article

A preprint and the article it became count once when their titles match ([One citation per work](../2-specification/counting-rules.md#one-citation-per-work), December 2026). A preprint whose title changed before publication is still counted beside its article. Crossref's `is-preprint-of` relation, which Copernicus deposits, could link these too. Check first how many such pairs there are.

Affects: `citations/filters.py`, the Crossref metadata fetched in `works.py`, and the counting rules.

## 2. Move the EDS citation API to `Results/v4`, then retire `Results/v3`

`Results/v3` exists only because the EDS citation API reads it. Once the API reads `Results/v4`, stop writing v3 (`publish --no-v3`, or `write_v3 = False`), drop section 1c of the notebook, and remove the v3 code in `publish.py`.

## 3. Rotate the old Overton API key

v3 had the Overton key in its code, so it is in the git history. The v4 pipeline reads a new key from the `OVERTON_API_KEY` secret; the old one should be revoked.

## 4. Merge version DOIs of one Zenodo or figshare record

About 20 counted links are version DOIs of one Zenodo or figshare record citing the same dataset. Both are published DOIs, so [One citation per work](../2-specification/counting-rules.md#one-citation-per-work) never merges them. Zenodo's concept DOI (`IsVersionOf`) could. (A DOI beside an OpenAIRE or repository record of the same work has been counted once since December 2026.)

## 5. Fewer Scholexplorer requests

Scholexplorer is queried once per dataset (6,000+ requests). Try querying by target publisher instead, and check it returns the same links before switching.

## 6. Publish these docs as a site

The docstrings are ready for mkdocstrings. See [Documentation](../5-technical/documentation.md) for a tested configuration.

## 7. Remove the unused `PublishBlocked` exception

`citations/publish.py` defines `PublishBlocked` but nothing raises it: `run_publish` returns `"blocked"`. Remove it, or raise it from `run_publish` and catch it in the CLI.
