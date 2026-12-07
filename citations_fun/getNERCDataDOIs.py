import requests
import time
import json
import numpy as np
import pandas as pd
from requests.adapters import HTTPAdapter
from requests.packages.urllib3.util.retry import Retry
from pathlib import Path



class InventoryIncomplete(RuntimeError):
    """Fewer unique DOIs were downloaded than DataCite reports for the client."""


def getNERCDataDOIs():
    """
    A function to collect all the datasets published by NERC on DataCite

    Pages by cursor, which has no 10,000-record limit and skips no pages
    (page-number paging missed some DOIs and repeated others), drops repeated
    records, and raises if the number of unique DOIs is not the total DataCite
    reports, or if a page cannot be fetched. The notebook then fails, the
    Action commits nothing, and the previous list stays in use: it used to
    skip a page that failed and write a short list.

    Each record also carries `data_citation_count`, DataCite's citationCount,
    which the DataCite notebook uses to find the cited datasets, and
    `data_related_identifiers`, the record's links as [relationType,
    relatedIdentifier] pairs, which it checks DataCite's events against
    (citations_fun/checkEvents.py). Both come with the records already
    downloaded here: no extra requests.
    """

    
    # Helper functions for processing
    def extract_title(title_list):
        if isinstance(title_list, list) and title_list:
            return title_list[0].get("title", "No title given")
        return "No title given"
    
    def process_creators(creators):
        if isinstance(creators, list):
            return [individual.get('name', '') for individual in creators]
        return []
    


    def process_publisher(publisher, doi):

        if type(publisher) == float or publisher is None:
            publisher_processed = publisher
            print("Publisher is type float or None: ", publisher, doi)

            return(publisher_processed)
        else:
            pass

        dataCentreName_lower = publisher.lower() # make it all lowercase as 'in' operator used below is case sensitive

        if 'polar' in dataCentreName_lower:
            publisher_processed = 'Polar Data Centre (PDC)'
        elif 'atmospheric' in dataCentreName_lower or 'badc' in dataCentreName_lower or 'earth' in dataCentreName_lower:
            publisher_processed = 'Centre for Environmental Data Analysis (CEDA)'
        elif 'oceanographic' in dataCentreName_lower:
            publisher_processed = 'British Oceanographic Data Centre (BODC)'
        elif 'geological' in dataCentreName_lower or 'geoscience' in dataCentreName_lower:
            publisher_processed = 'National Geoscience Data Centre (NGDC)'
        elif 'environmental information' in dataCentreName_lower:
            publisher_processed = 'Environmental Information Data Centre (EIDC)'
        elif 'environmental data' in dataCentreName_lower:
            publisher_processed = 'Centre for Environmental Data Analysis (CEDA)'
        else:
            publisher_processed = publisher
            print("Publisher text did not fit into expected categories: ",  publisher)

        return publisher_processed

    

    # Setup a session with retries
    session = requests.Session()
    retries = Retry(
        total=5,
        backoff_factor=1,
        status_forcelist=[429, 500, 502, 503, 504], 
        raise_on_status=False  
    )
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
  
    url = 'https://api.datacite.org/dois'
    params = {"client-id": "bl.nerc", "page[size]": 1000, "page[cursor]": 1}
    headers = {"Accept": "application/json"}
    dataCiteInfo = []  # create an empty list in which all the DataCite info will be placed
    seen, duplicates, total = set(), 0, None

    # loop through pages, following each page's "next" link (it carries the cursor)
    for p in range(1, 1001):
        r = session.get(url, headers=headers, params=params, timeout=60)
        r.raise_for_status()  # a failed page fails the stage rather than being skipped
        data = r.json()
        if total is None:
            total = data.get('meta', {}).get('total')
        records = data.get('data', [])

        # loop through records on this page
        for record in records:
            attributes = record.get('attributes', {})
            publisher = attributes.get('publisher', '')
            doi = attributes.get('doi', '')
            if doi.lower() in seen:
                duplicates += 1
                continue
            seen.add(doi.lower())
            title_unprocessed = attributes.get('titles', [])
            publicationYear = attributes.get('publicationYear', '')
            creators = attributes.get('creators', [])

            processed_title = extract_title(title_unprocessed)
            processed_creators = process_creators(creators)
            processed_publisher = process_publisher(publisher, doi)
            try:
                publicationYear = int(publicationYear)
            except:
                pass

            record_dict = {
                "data_publisher": processed_publisher,
                "data_doi": doi,
                "data_title": processed_title,
                "data_publication_year": publicationYear,
                "data_authors": processed_creators,
                "data_citation_count": int(attributes.get('citationCount') or 0),
                "data_related_identifiers": [
                    [rel.get('relationType'), rel.get('relatedIdentifier')]
                    for rel in attributes.get('relatedIdentifiers') or []
                    if isinstance(rel, dict) and rel.get('relatedIdentifier')
                ],
                "data_page_number": p,
                "data_self_link": url,
            }
            dataCiteInfo.append(record_dict)
        print(f"Page {p}: {len(dataCiteInfo)} of {total} DOIs")

        url = data.get('links', {}).get('next')
        params = None
        if not url or not records:
            print("Reached final page.")
            break

    print(f"{len(dataCiteInfo)} unique DOIs ({duplicates} repeated records dropped); DataCite reports {total}")
    if total is not None and len(dataCiteInfo) != total:
        message = f"{len(dataCiteInfo)} unique DOIs retrieved but DataCite reports {total}; not replacing the inventory."
        print(f"::error::{message}")
        raise InventoryIncomplete(message)

    # Write the collected data to a JSON file
    output_file = Path("Results/intermediate_data/nerc_datacite_dois.json")
    output_file.parent.mkdir(parents=True, exist_ok=True)

    with open(output_file, 'w') as f:
        json.dump(dataCiteInfo, f, indent=4)
    print(f"Data written to {output_file}")

    print('Done!')

    return dataCiteInfo
