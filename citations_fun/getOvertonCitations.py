# functions to harvest nerc dataset citations from Overton
import os, re, requests, time, json
import pandas as pd
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from citations_fun.checkResults import write_stage_results

def redact(text):
    """Hide the API key in a URL or error message before it is printed.

    Args:
        text: Any text.

    Returns:
        The text with ``api_key=...`` replaced by ``api_key=***``.
    """
    return re.sub(r"(api_key=)[^&\s]+", r"\1***", str(text))


def getOvertonCitations(nerc_datacite_dois_df):
    # The key comes from the OVERTON_API_KEY environment variable (a repository
    # secret in the Action). It used to be written here, so the old key is in the
    # git history and should be rotated.
    api_key = os.environ.get("OVERTON_API_KEY")
    if not api_key:
        raise RuntimeError("OVERTON_API_KEY is not set; add it as a repository secret. "
                           "Not writing results, so the previous ones are kept.")
    
    session = requests.Session()
    retries = Retry(
        total=5,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"] # Added POST to allowed methods for retries
    )
    session.mount("https://", HTTPAdapter(max_retries=retries))

    # 1. Extract DOIs and generate the set
    dois_list = nerc_datacite_dois_df['data_doi'].dropna().tolist()
    dois_payload = "\n".join(dois_list)
    
    set_url = f"https://app.overton.io/generate_id_set.php?format=json&api_key={api_key}"
    headers = {'Content-Type': 'application/x-www-form-urlencoded'}
    
    print("Generating Overton DOI set...")
    try:
        set_response = session.post(set_url, headers=headers, data={'dois': dois_payload}, timeout=30)
        set_response.raise_for_status()
        set_data = set_response.json()
    except requests.RequestException as e:
        # Returning nothing here used to publish "no Overton citations"; fail instead.
        raise RuntimeError(f"Failed to generate the Overton DOI set: {redact(e)}") from None

    if 'set' not in set_data:
        raise RuntimeError(f"Error generating the Overton DOI set: {set_data.get('error', 'Unknown error')} "
                           f"{set_data.get('warnings', '')}")

    overton_set_id = set_data['set']
    print(f"Successfully generated set ID: {overton_set_id}")

    # 2. Fetch the paginated results using the generated set_id
    results = []
    search_url = f"https://app.overton.io/documents.php?plain_dois_cited={overton_set_id}&format=json&api_key={api_key}"
    
    while search_url:
        start = time.time()
        
        try:
            r = session.get(search_url, timeout=30)
            r.raise_for_status()
            page_data = r.json()
            
            page_results = page_data.get('results', [])
            if page_results:
                # Appending the list of results keeps the nested list structure 
                # required by processOvertonResults (list of lists)
                results.append(page_results)
                
            current_page = page_data.get('query', {}).get('current_page', 'Unknown')
            total_pages = page_data.get('query', {}).get('pages', 'Unknown')
            print(f"Processed page {current_page} of {total_pages}")
            
            search_url = page_data.get('query', {}).get('next_page_url')
            
        except requests.RequestException as e:
            # Stopping here used to keep the pages fetched so far: a short result
            # published as if it were complete. Fail the stage instead.
            raise RuntimeError(f"Error fetching Overton results: {redact(e)}") from None

        elapsed = time.time() - start
        
        # Enforce at least 1s between requests to respect the rate limit
        if elapsed < 1:
            time.sleep(1.05 - elapsed)
            
    return results


def explode_highlights(documents_df, known_dois):
    """One row per NERC dataset each Overton document cites.

    Args:
        documents_df: Overton documents, with their ``highlights`` lists.
        known_dois: Lower-case DOIs of the NERC datasets.

    Returns:
        The documents, repeated once per distinct cited NERC dataset, with
        ``type`` (the highlight's relation, ``references`` by default) and
        ``doi`` (lower case) columns. Highlights of DOIs outside the inventory
        are left out.
    """
    rows = []
    for doc in documents_df.to_dict(orient="records"):
        seen = set()
        highlights = doc.get("highlights")
        for highlight in highlights if isinstance(highlights, list) else []:
            if not isinstance(highlight, dict) or not highlight.get("doi"):
                continue
            doi = str(highlight["doi"]).strip().lower()
            if doi in seen or doi not in known_dois:
                continue
            seen.add(doi)
            rows.append({**doc, "type": highlight.get("type") or "references", "doi": doi})
    print(f"{len(documents_df)} documents, {len(rows)} citations of NERC datasets")
    return pd.DataFrame(rows, columns=list(documents_df.columns) + ["type", "doi"])


def processOvertonResults(results):
    flat_results = [d for sublist in results for d in sublist]
    overton_df = pd.DataFrame(flat_results)
    # overton_df.to_csv("results/overton_list.csv", index= False )

    # extract columns we're interested in
    overton_df_sub = overton_df[['title', 'authors', 'published_on', 'document_url', 'highlights', 'source', 'overton_policy_document_series']]


    # NERC dataset DOIs, to keep only the highlights that cite one of them
    with open("Results/intermediate_data/nerc_datacite_dois.json") as f:
        nerc_datacite_dois = json.load(f)
    nerc_datacite_dois_df = pd.DataFrame(nerc_datacite_dois)

    # One row per NERC dataset each document cites. Only the first highlight was
    # read before, so a document citing several NERC datasets credited only one.
    overton_df_sub = explode_highlights(overton_df_sub, set(nerc_datacite_dois_df["data_doi"].str.lower()))

    # extract title from source dictionary to get pub_publisher
    overton_df_sub["pub_publisher"] = overton_df_sub["source"].apply(
        lambda x: x.get("title") if isinstance(x, dict) else None
    )

    # drop highlights and source columns - no longer needed
    overton_df_sub = overton_df_sub.drop(['highlights', 'source'], axis = 1)

    # rename columns
    cols = {"title":"pub_title", 'authors':'pub_authors', 'published_on':'pub_date', 'document_url':'pub_doi', 'type':'relation_type', 'doi':'data_doi', 'overton_policy_document_series':'pub_type'}
    overton_df_sub = overton_df_sub.rename(columns = cols)

    # merge with nerc_datacite_dois_df before writing to latest_results_overton.csv
    nerc_datacite_dois_df = nerc_datacite_dois_df.assign(data_doi=nerc_datacite_dois_df["data_doi"].str.lower())
    overton_df_merged = overton_df_sub.merge(
        nerc_datacite_dois_df,
        left_on='data_doi',
        right_on='data_doi',
        how='left'
    )

    overton_df_merged = overton_df_merged.drop(['data_page_number', 'data_self_link'], axis = 1)

    # add column source-id
    source_id = ['overton'] * len(overton_df_merged)
    overton_df_merged['source_id'] = source_id

    # re-oder columns
    overton_df_merged = overton_df_merged[[
        'data_doi', 'data_publisher', 'data_title', 'data_publication_year', 'data_authors',
        'relation_type', 'pub_doi', 'pub_title', 'pub_date', 'pub_authors', 'pub_type', 'pub_publisher', 'source_id'
    ]]

    # Sort rows to minimize git diffs and reset the index
    overton_df_merged = overton_df_merged.sort_values(by=['data_doi', 'pub_doi']).reset_index(drop=True)
    
    # write to file, unless the results are empty or have far fewer links than
    # last time (citations_fun/checkResults.py)
    write_stage_results(overton_df_merged,
                        "Results/intermediate_data/latest_results_overton.csv",
                        "Results/intermediate_data/latest_results_overton.pkl",
                        "Overton")


    return overton_df_merged
