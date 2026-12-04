# NERC Data Centre Citations

Collects the links between datasets published by the NERC Environmental Data Service (EDS) data centres (DataCite client `bl.nerc`) and the works that cite or relate to them, from DataCite, Scholexplorer, Overton and Crossref. It classifies each link, and publishes the results in `Results/v4` and, for the EDS citation API, in `Results/v3`.

This is not a census of every citation. It covers what those sources expose openly.

## How it runs

Each stage is a Jupyter notebook, run weekly by its own GitHub Action with [papermill](https://papermill.readthedocs.io/). The notebooks run the stages of the `citations` package in `citations/`. The executed copy of each notebook is saved in `executed_notebooks/`, which is where to look for errors.

| Stage (Action) | Notebook | Sunday, UTC | Does |
|---|---|---|---|
| NERC dataset DOIs from DataCite | `nerc_dataset_DOIs.ipynb` | 00:00 | Every DOI of `bl.nerc`, checked against DataCite's own total |
| Get citations from DataCite | `nerc_dataset_citations_dataCite.ipynb` | 02:00 | The citations DataCite counts for each cited dataset, including journal reference lists, and the relations in the datasets' own metadata |
| Get citations from Scholexplorer | `nerc_dataset_citations_scholix.ipynb` | 04:00 | Every Scholix link to each dataset, with its relation |
| Get citations from Crossref | `nerc_dataset_citations_crossref.ipynb` | 08:00 | Crossref's data citations |
| Get citations from Overton | `nerc_dataset_citations_overton.ipynb` | 12:00 | Policy documents, one link for every NERC dataset each one cites |
| Merge, filter and publish the citations | `nerc_dataset_citations_merge_results.ipynb` | 23:00 | Citing-work metadata and citation strings, one classified link per dataset and citing work, the guards, and `Results/v4` and `Results/v3` |

The stages share a SQLite store (`data/citations.sqlite`), which the Actions carry from one stage to the next, and from week to week, in the Actions cache. It is never committed. Each Action can also be run by hand from the Actions tab. The stages queue rather than overlap.

**A failed stage never replaces good data.** A harvest only replaces the previous one when it succeeds. A harvest with more than 2% failed requests is *partial* and the next run resumes it. A harvest that lost more than 20% of its links is *rejected*. Publishing is refused, and the previous results stay, when:
- the inventory, DataCite or Scholexplorer has no successful harvest in the last 8 days;
- a required source lost more than 20% of its links since the last published results;
- DataCite's harvest is incomplete for more than 5% of DataCite-cited datasets.

A failed or blocked stage fails its Action and opens an issue labelled `citations-pipeline`. When a drop in links is real, run the source's Action by hand with `accept_drop` ticked, and the merge's with the source named in `accept_drop`. `force` publishes despite a guard and records that in `manifest.json`.

### Settings

| Name | Kind | Needed for |
|---|---|---|
| `OVERTON_API_KEY` | repository secret | Overton; it is skipped without it |
| `CITATIONS_MAILTO` | repository variable, optional | a contact email for the Crossref and DataCite polite pools, which allow more requests |

## What is counted

A **link** is one dataset and one citing work, with every source that reported it. Each link gets a relation class:

- **Counted:** `citation` and `supplement` links.
- **Published but not counted:** `documentation`, `other`, `dataset-link` (the citing work is itself a NERC dataset), `version-or-part` and `similarity` (Scholexplorer's recommendations). These are related links.

A link is **excluded**, but still published with its reason, when:
- it is a self-link;
- it is a comment or reply, or a peer review;
- it is an EGU General Assembly abstract (EGUsphere preprints are counted);
- it is a GBIF download;
- the work was issued two or more years before the dataset.

## Output

`Results/v4`:

| File | One row per |
|---|---|
| `datasets.csv`, `datasets.json` | `bl.nerc` DOI, cited or not |
| `links.csv`, `links.jsonl` | dataset × citing work, with `relation_class`, `counted`, `status`, `exclusion_reason`, `sources`, `first_seen` and `last_seen` |
| `works.csv`, `works.json` | citing work, with its metadata and citation text |
| `reconciliation.csv` | dataset, compared with DataCite's own `citationCount` |
| `manifest.json` | run: each source's status and age, the counts, the guard results, and the sha256 of every file |

`Results/v3` keeps the shape and types the EDS citation API reads: the same columns in the same order, the same encodings, the JSON on one line, `data_publication_year` as a float, and placeholder text instead of empty values. It holds the counted links (`latest_results.csv`, `.json`) and the excluded ones (`filtered_out_df.csv`). Section 1c of `inspect_results.ipynb` checks the format against upstream's files.

`Results/v1` and `Results/v2` hold earlier versions of the results and are no longer updated.

### Test runs on a branch or fork

`.github/workflows/full_run.yml` runs every notebook in order on the branch you choose and keeps the results (`Results/v4`, `Results/v3`, the executed notebooks and the store) as a run artifact. It never commits. Start it from the Actions tab: "Full run (results as artifacts only)", then Run workflow, then pick the branch. GitHub only shows the button for workflows on the default branch. Its store is kept per branch, apart from the weekly store, so re-running a run stopped by the time limit carries on where it stopped; `fresh_store` starts afresh. On a fork, enable Actions and add the `OVERTON_API_KEY` secret first.

## Running locally

```
pip install -r requirements.txt
export CITATIONS_MAILTO=you@example.org   # optional
papermill nerc_dataset_DOIs.ipynb executed_notebooks/nerc_dataset_DOIs_executed.ipynb
```

Run from the repository root, in the order above. A first run on an empty store fetches every citing work's metadata and takes much longer than later runs. `python -m citations status` shows what ran and which harvest each source is using. `python -m citations all` runs every stage in one go and publishes the same results.

`inspect_results.ipynb` validates and summarises the published results (`pip install -e ".[notebook]"`).

## Tests

```
pytest
```

The tests are offline: fakes stand in for every API. `tests/test_notebooks.py` runs the six notebooks one after another, and `python -m citations all`, on the same fake APIs and checks they publish identical files. `.github/workflows/tests.yml` runs the tests on every pull request.

## Authors

Matthew Nichols (UKCEH) wrote the original pipeline. The Crossref functions were adapted from the demo notebooks in the Crossref [rest-api-doc](https://github.com/CrossRef/rest-api-doc) repository.
