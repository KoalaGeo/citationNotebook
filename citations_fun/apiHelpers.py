"""Shared helpers for calling the APIs politely, and in parallel where it saves hours.

Each stage spends almost all its time waiting on an API. Looking up each DOI
once, a few at a time, within the API's published rate limit, is what keeps
the Scholexplorer stage inside GitHub's 6-hour job limit.
"""

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# Requests per second, a little under each API's published limit for clients
# that send no contact details. Crossref: 5 a second for single records.
# DataCite: 500 requests per 5 minutes. doi.org passes content negotiation to
# the DOI's registration agency, so it is paced at the lower of the two.
RATE_CROSSREF = 4.5
RATE_DATACITE = 1.6
RATE_DOI_ORG = 1.6
# With a contact email (CITATIONS_MAILTO) both allow about twice as many.
RATE_CROSSREF_POLITE = 9
RATE_DATACITE_POLITE = 3.2
# Crossref's list queries (the data-citations endpoint is one): 1 a second, 1 at a
# time, without a contact email; 3 a second, 3 at a time, with one.
RATE_CROSSREF_LIST = 0.9
RATE_CROSSREF_LIST_POLITE = 2.7


def mailto():
    """The contact email for the APIs' polite pools, from ``CITATIONS_MAILTO``.

    Returns:
        The address, or None when it is not set.
    """
    return os.environ.get("CITATIONS_MAILTO") or None


def user_agent():
    """A User-Agent naming the pipeline and, if set, the contact email.

    Returns:
        The header value.
    """
    contact = mailto()
    return ("NERC-EDS-citationNotebook (+https://github.com/NERC-EDS/citationNotebook"
            + (f"; mailto:{contact}" if contact else "") + ")")


def make_session(total=5, backoff_factor=1):
    """A requests session that retries rate-limited and failed requests.

    Retries 429 and 5xx responses with backoff, honouring ``Retry-After``,
    and sends `user_agent`.

    Args:
        total: How many times to retry.
        backoff_factor: Seconds to back off, doubled on each retry.

    Returns:
        The session. Give each thread its own (see `map_parallel`).
    """
    session = requests.Session()
    retries = Retry(
        total=total,
        backoff_factor=backoff_factor,
        status_forcelist=[429, 500, 502, 503, 504],
        allowed_methods=["GET", "POST"],
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retries)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update({"User-Agent": user_agent()})
    return session


class RateLimiter:
    """Keep requests from every thread under a rate, in requests per second.

    Each call to `wait` books the next free turn under a lock and sleeps
    outside it, so threads take turns without holding each other up.
    """

    def __init__(self, rate):
        """Create the limiter.

        Args:
            rate: Requests per second, across all threads.
        """
        self.interval = 1.0 / rate
        self._lock = threading.Lock()
        self._next = 0.0

    def wait(self):
        """Block until this thread's turn."""
        with self._lock:
            now = time.monotonic()
            turn = max(now, self._next)
            self._next = turn + self.interval
        if turn > now:
            time.sleep(turn - now)


def map_parallel(fn, items, workers=4, progress_every=500, label="items"):
    """Run ``fn(session, item)`` for each item in worker threads.

    Each thread has its own retrying session. An exception from one item is
    returned, not raised, so one bad DOI cannot stop the stage; the caller
    decides what an error rate means.

    Args:
        fn: Called as ``fn(session, item)``.
        items: The items, each processed once.
        workers: Threads. Pace the requests inside `fn` with a `RateLimiter`.
        progress_every: Print progress after this many items.
        label: What the items are, for the progress lines.

    Returns:
        ``{item: (result, error)}``, with `error` None on success.
    """
    items = list(items)
    local = threading.local()
    done = [0]
    lock = threading.Lock()

    def one(item):
        session = getattr(local, "session", None)
        if session is None:
            session = local.session = make_session()
        try:
            result = (fn(session, item), None)
        except Exception as error:  # recorded per item; see the docstring
            result = (None, error)
        with lock:
            done[0] += 1
            if done[0] % progress_every == 0:
                print(f"{done[0]} of {len(items)} {label}")
        return item, result

    started = time.monotonic()
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        out = dict(pool.map(one, items))
    errors = sum(error is not None for _, error in out.values())
    print(f"{len(items)} {label} in {time.monotonic() - started:.0f}s, {errors} errors")
    return out
