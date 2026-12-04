import pandas as pd
import requests

from citations_fun.apiHelpers import RATE_DOI_ORG, RATE_DATACITE_POLITE, RateLimiter, mailto, map_parallel

# Check publication type 
def checkDOIpubType(publicationDOI):
    doi_url = 'https://doi.org/' + publicationDOI
    
    try:
        r = requests.get(doi_url, headers={"Accept": "application/json"}) # sometimes throws up unexpected errors
        print(r.status_code, publicationDOI)

        # sometimes the API call returns info in a format that is not JSON 
        pubType = r.json()['type'] # check if returned info is in json format and if there is publication type info
        print(pubType) 
        
        if 'subtype' in r.json() == True:
            pubSubType = r.json()['subtype']
            # print(pubType, ': ', publicationDOI)
        else:
            # print(pubType, ': ', publicationDOI)
            pubSubType = 'None'
            
    except Exception as e: # if unexpected error or returned info is not in json format put pubtype as unknown to be dealt with later
        # print('no json: ', publicationDOI)
        pubType = 'unknown'
        pubSubType = 'unknown'
          
    return pubType, pubSubType 



# Types not worth keeping from last week: a failed lookup, or Scholexplorer's own
# generic type kept when the lookup failed. These DOIs are looked up again.
NOT_REUSED = {"unknown", "not a doi", "publication", "literature", "Info not given", "API request failed"}
PREVIOUS_RESULTS = "Results/intermediate_data/latest_results_scholex.pkl"


def lookup_type(session, doi, limiter):
    """The publication type of one DOI.

    Asks doi.org (content negotiation) first. If that gives no type, asks the
    DOI's registration agency directly: DataCite's or Crossref's API.

    Args:
        session: The requests session.
        doi: The publication's DOI.
        limiter: Paces the requests.

    Returns:
        The type, or ``"unknown"``.
    """
    limiter.wait()
    try:
        r = session.get('https://doi.org/' + doi, headers={"Accept": "application/json"}, timeout=60)
        pub_type = r.json().get('type') if r.status_code == 200 else None
    except ValueError:
        pub_type = None
    if pub_type:
        return pub_type
    if len(doi) >= 100:  # not a single DOI
        return 'unknown'
    limiter.wait()
    try:
        registry = session.get('https://doi.org/doiRA/' + doi, timeout=60).json()[0]['RA']
    except (ValueError, IndexError, KeyError, TypeError):
        return 'unknown'
    limiter.wait()
    try:
        if registry == 'DataCite':
            r = session.get('https://api.datacite.org/dois/' + doi, timeout=60)
            return r.json()['data']['attributes']['types']['citeproc'] or 'unknown'
        if registry == 'Crossref':
            r = session.get('https://api.crossref.org/works/' + doi, timeout=60)
            return r.json()['message']['type'] or 'unknown'
    except (ValueError, KeyError, TypeError):
        pass
    return 'unknown'


def previous_types(path=PREVIOUS_RESULTS):
    """Publication types found last week, to reuse rather than look up again.

    Args:
        path: The Scholexplorer results last committed.

    Returns:
        ``{pub_doi (lower case): type}``, leaving out failed lookups and
        generic types (`NOT_REUSED`), which are looked up again.
    """
    try:
        previous = pd.read_pickle(path)
    except (OSError, ValueError, EOFError):
        return {}
    types = {}
    for doi, pub_type in zip(previous['pub_doi'], previous['pub_type']):
        if isinstance(doi, str) and isinstance(pub_type, str) and pub_type not in NOT_REUSED:
            types.setdefault(doi.lower(), pub_type)
    return types


# get publication type information
def getPublicationType(scholex_df, workers=4, previous_path=PREVIOUS_RESULTS):
    """Add each publication's type, from doi.org or its registration agency.

    This took most of the stage's 5 to 6 hours: every row was looked up one
    at a time (17,553 rows for 7,089 publications in November 2026). Now each
    DOI is looked up once, four at a time within the rate limit; types found
    last week are reused; and NERC dataset DOIs (10.5285/) are datasets
    without asking. A normal week looks up only the new publications.

    Args:
        scholex_df: Scholexplorer results with ``pub_doi`` and ``pub_type``
            (Scholexplorer's own, generic type).
        workers: Parallel requests.
        previous_path: Last week's results, whose types are reused.

    Returns:
        The dataframe with ``pub_type`` set to the more specific of
        Scholexplorer's type and the one looked up (`merge_publication_types`).
    """
    pub_dois = scholex_df['pub_doi']
    is_doi = pub_dois.apply(lambda d: isinstance(d, str) and '10.' in d)
    known = previous_types(previous_path)
    for doi in pub_dois[is_doi]:
        if doi.lower().startswith('10.5285/'):
            known.setdefault(doi.lower(), 'dataset')
    to_fetch = sorted({d for d in pub_dois[is_doi] if d.lower() not in known})
    print(f"{len(scholex_df)} rows, {is_doi.sum()} with a DOI; {len(to_fetch)} DOIs to look up, "
          f"the rest known from last week or NERC datasets")

    limiter = RateLimiter(RATE_DATACITE_POLITE if mailto() else RATE_DOI_ORG)
    fetched = map_parallel(lambda session, doi: lookup_type(session, doi, limiter), to_fetch,
                           workers=workers, progress_every=250, label="DOIs")

    def looked_up(doi):
        if not (isinstance(doi, str) and '10.' in doi):
            return "not a doi"
        if doi.lower() in known:
            return known[doi.lower()]
        pub_type, error = fetched.get(doi, (None, None))
        return pub_type or 'unknown'

    looked_up_types = pub_dois.apply(looked_up)
    merged = [merge_publication_types(a, b) for a, b in zip(scholex_df['pub_type'], looked_up_types)]
    scholex_df = scholex_df.drop(columns=['pub_type'])
    scholex_df['pub_type'] = merged  # last column, as before
    print('Done!')
    return scholex_df

# decision function to choose between publication type from original Scholex call and getPublicationType function
def merge_publication_types(t1, t2):
    # identical
    if t1 == t2:
        return t1

    # handle unknown / not a doi
    if t1 in ("unknown", "not a doi"):
        return t2
    if t2 in ("unknown", "not a doi"):
        return t1

    # literature with a more specific type
    if t1 == "literature":
        return t2
    if t2 == "literature":
        return t1

    # dataset with a more specific type
    if t1 == "dataset":
        return t2
    if t2 == "dataset":
        return t1

    # default
    return t2