# NERC Data Centre Citations

Collects citations of datasets published by the NERC Environmental Data Service (EDS) data centres from open APIs, merges and filters them, and publishes the results in `Results/v3/`, which the EDS citations API ingests.

This is not a complete list of every citation, and some of the citations it finds are wrong.

## How it runs

Each stage is a Jupyter notebook, run with [papermill](https://papermill.readthedocs.io/) by one GitHub Action, `.github/workflows/weekly_citations.yml`, every Sunday from 00:17 UTC. It runs the tests, then the inventory, then the DataCite, Scholexplorer, Overton and Crossref stages at the same time, then the merge, each as a separate job. A full run takes about two hours. The last job commits what every stage that succeeded produced back to `main`, in one commit. The executed copy of each notebook is saved in `executed_notebooks/`; for a stage that failed, it is kept with the run, as the artifact `failed-<stage>-<run id>`, which is where to look for errors.

| Stage (job) | Notebook | Output |
|---|---|---|
| NERC dataset DOIs from DataCite (`inventory`) | `nerc_dataset_DOIs.ipynb` | `Results/intermediate_data/nerc_datacite_dois.json` |
| DataCite citation events (`sources`, `dataCite`) | `nerc_dataset_citations_dataCite.ipynb` | `Results/intermediate_data/latest_results_dataCite.csv` / `.pkl` |
| Scholexplorer, Scholix v3 (`sources`, `scholex`) | `nerc_dataset_citations_scholix.ipynb` | `Results/intermediate_data/latest_results_scholex.csv` / `.pkl` |
| Overton policy documents (`sources`, `overton`) | `nerc_dataset_citations_overton.ipynb` | `Results/intermediate_data/latest_results_overton.csv` / `.pkl` |
| Crossref data citations (`sources`, `crossref`) | `nerc_dataset_citations_crossref.ipynb` | `Results/intermediate_data/latest_results_crossref.csv` / `.pkl` |
| Merge, filter, citation strings (`merge`) | `nerc_dataset_citations_merge_results.ipynb` | `Results/v3/latest_results.csv` / `.json`, `Results/v3/filtered_out_df.csv` |

The four source stages each read `nerc_datacite_dois.json`, which also standardises the data centre names, and the merge reads their `.pkl` files: from this run for the stages that succeeded, otherwise as last committed. The Action can also be run by hand from the Actions tab ("Weekly citations", Run workflow), choosing which source stages to run; the inventory and the merge always run. It commits only on the default branch.

The inventory stage checks that it found every DOI DataCite reports for `bl.nerc`, and keeps each record's related identifiers. The DataCite stage takes the citations DataCite counts for each cited dataset, including those recorded with the article as subject (citations from journal reference lists, which Crossref deposits as "article references dataset"). It drops the events whose link is no longer in DataCite's records: DataCite keeps an event after the record it came from changes, so a link a data centre had replaced or removed was still counted (`citations_fun/checkEvents.py`). It looks up each citing work's title, type, authors and date as CSL JSON, which both Crossref and DataCite return, so works registered with DataCite (other NERC datasets among them) have them too.

**A failed stage keeps the previous results.** Each source stage refuses to write results that are empty, that hold more than 20% fewer dataset/publication pairs than the results it last committed, or for which more than 2% of its requests failed (`citations_fun/checkResults.py`). The notebook then fails, that stage's results are not committed, and the run is annotated with the reason; the other stages carry on, using the results already committed for the failed one. The inventory stage does the same when it finds fewer DOIs than DataCite reports. The merge stage refuses to replace `Results/v3` with results holding more than 20% fewer citations than the last committed ones. Failing tests stop the run before anything is fetched.

**When a drop is real**, run "Weekly citations" by hand (Actions tab, Run workflow), choose the sources, and tick `accept_drop`: it accepts the drop in the source stages and in the merge. The first run after a change to what is counted needs it. The first run of this version publishes about a fifth fewer citations than before, because similarity links, versions and parts, and the same work cited twice are no longer counted; that is close to the 20% limit, so tick it.

The merge stage:
- counts only citations and supplements of a dataset, by any work, another NERC dataset included, as DataCite's `citationCount` counts them (`citations_fun/relationClasses.py`); similarity recommendations, versions and parts, and documentation are not counted
- removes duplicate citations (same dataset and publication, however the DOI or URL is written: in any case, with or without doi.org or a trailing slash, with a doubled DOI prefix such as `10.1016/10.1111/...`, or as an OpenAIRE, handle or PubMed id or a link to it); when a source reports the same pair more than once, a citation wins over any other relation; a publisher's URL holding the DOI (`https://pubs.acs.org/doi/10.1021/...`) is the same work as the DOI
- counts a work cited in two forms once, in its best form: a preprint beside the article it became (an ESSD discussion paper and the final paper, an EGUsphere preprint), or a record without a DOI (OpenAIRE, a handle) beside the work's DOI. Two rows are the same work when their titles match and their authors have a surname in common; two published works, or two preprints, are never merged
- gives a work with no DOI a link: a handle, PubMed or PMC id becomes a link to it, and an OpenAIRE record a link to its OpenAIRE page
- filters out self-links, comments and replies on preprints, peer reviews, EGU General Assembly abstracts (EGUsphere preprints are kept), GBIF downloads, publications two or more years older than the dataset (not another NERC dataset, whose record can gain a citation after it was first published, as in v4), and links to datasets no longer in the inventory
- writes everything it does not count to `Results/v3/filtered_out_df.csv`
- maps publication types to Crossref's vocabulary
- adds a formatted citation string for each publication, or a link to it when there is nothing to build one from
- keeps the `date_added` of citations already present in the previous results.

### Settings

| Name | Kind | Needed for |
|---|---|---|
| `OVERTON_API_KEY` | repository secret | the Overton stage, which fails without it |
| `CITATIONS_MAILTO` | repository variable, optional | a contact email sent with DataCite, Crossref and doi.org requests, which earns higher rate limits (the Crossref stage takes about 40 minutes with it, about 2 hours without) |

### Test runs on a branch or fork

`.github/workflows/full_run.yml` runs every stage on the branch you choose and keeps the results (`Results/v3`, the stages' results and the executed notebooks) as a run artifact. It never commits. Start it from the Actions tab: "Full run (results as artifacts only)", then Run workflow, then pick the branch. GitHub only shows the button for workflows on the default branch. On a fork, enable Actions and add the `OVERTON_API_KEY` secret first.

## Running locally

```
pip install -r requirements.txt
papermill nerc_dataset_citations_scholix.ipynb executed_notebooks/nerc_dataset_citations_scholix_executed.ipynb
```

Run from the repository root, since the notebooks use paths relative to it. The helper functions are in `citations_fun/`. A full run of all stages takes several hours. `inspect_results.ipynb` is for checking the results by hand.

The tests run offline, with fakes in place of every API, and run on every pull request (`.github/workflows/tests.yml`):

```
pip install -r requirements.txt pytest
pytest tests
```

## Output

`Results/v3/latest_results.csv` has one row per citation, with these columns:

`data_doi`, `data_publisher`, `data_title`, `data_publication_year`, `data_authors`, `relation_type_id`, `publication_doi`, `publication_title`, `publication_date`, `publication_authors`, `citation_event_source`, `pub_publisher`, `publication_type`, `publicationYear`, `PubCitationStr`, `data_doi_url`, `publication_doi_url`, `date_added`

`Results/v3/latest_results.json` holds the same records, grouped under the data centre (`data_publisher`) as the top-level key.

`citation_event_source` is the source that found the citation: `datacite-crossref`, `datacite-related`, `datacite-url`, `crossref` and `datacite` from DataCite (its events' sources), `scholex`, `overton`, or `crossref-datacitations` for Crossref's data citations (new).

`Results/v1/` and `Results/v2/` hold earlier versions of the results. The pipeline no longer updates them.

## Authors

Matthew Nichols (UKCEH)

## Acknowledgements

The Crossref functions were adapted from the demo notebooks in the Crossref [rest-api-doc](https://github.com/CrossRef/rest-api-doc) repository.
