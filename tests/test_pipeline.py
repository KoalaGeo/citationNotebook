"""End-to-end runs against a fake DataCite / Scholexplorer / Overton / Crossref world."""

import csv
import json

import pytest

from citations import citation_text, db
from citations.harvest import run_harvest
from citations.http import HttpError
from citations.inventory import run_inventory
from citations.merge import run_merge
from citations.publish import V3_COLUMNS, run_publish
from citations.works import run_works

from conftest import FakeClient, make_ctx

A, B, C = "10.5285/aaaa-ngdc", "10.5285/bbbb-pdc", "10.5285/cccc-pdc"
SEA_ICE = "Sea ice thickness in the Weddell Sea, 2019-2021"   # one work, as a preprint and an article


def record(doi, publisher, year, citations=0, related=()):
    """A DataCite JSON:API record for a test dataset.

    Args:
        doi: The dataset's DOI.
        publisher: The publisher name, which decides the data centre.
        year: The publication year.
        citations: DataCite's ``citationCount``.
        related: ``(relationType, relatedIdentifierType, relatedIdentifier)``
            tuples for ``relatedIdentifiers``.

    Returns:
        The record.
    """
    return {"id": doi, "type": "dois", "attributes": {
        "doi": doi, "titles": [{"title": f"Dataset {doi[-8:]}"}], "publisher": {"name": publisher},
        "publicationYear": year, "types": {"resourceTypeGeneral": "Dataset"}, "registered": f"{year}-01-01T00:00:00Z",
        "creators": [{"name": "Bloggs, Jo", "givenName": "Jo", "familyName": "Bloggs",
                      "nameIdentifiers": [{"nameIdentifier": "https://orcid.org/0000-0001", "nameIdentifierScheme": "ORCID"}]}],
        "citationCount": citations,
        "relatedIdentifiers": [{"relationType": r, "relatedIdentifierType": t, "relatedIdentifier": i} for r, t, i in related],
    }}


NGDC = "NERC EDS National Geoscience Data Centre"
PDC = "NERC EDS UK Polar Data Centre"
RECORDS = [
    record(A, NGDC, 2020, citations=2, related=[
        ("IsReferencedBy", "DOI", "10.1234/META-PAPER"),
        ("References", "DOI", "10.9999/outgoing"),          # the dataset cites it: not a link to the dataset
        ("IsDescribedBy", "URL", "https://example.org/docs/a.zip"),
    ]),
    record(B, PDC, 2021, related=[
        ("IsDocumentedBy", "DOI", A),                         # documented by another NERC dataset: related, not counted
    ]),
    record(C, PDC, 2018),                                   # two years older than A, which it cites
]


class World:
    """Mutable fake APIs, so a test can break one source."""

    def __init__(self):
        """Start with every API working and DataCite reporting three datasets."""
        self.total = 3
        self.scholix_fail = set()
        self.scholix_empty = False
        self.crossref_fail = set()

    # DataCite REST
    def dois(self, path, params):
        """DataCite ``/dois``: two pages of the inventory (repeating one record), or one dataset's record.

        Args:
            path: The request path.
            params: The query parameters.

        Returns:
            A page of records, dataset A's record with its citations, or None (404)
            for any other dataset.
        """
        if path == "/dois":
            if params.get("page[cursor]") == "1":
                return {"data": RECORDS[:2], "meta": {"total": self.total},
                        "links": {"next": "https://api.datacite.org/dois?client-id=bl.nerc&page%5Bcursor%5D=abc"}}
            assert params.get("affiliation") == "true"   # re-added to the cursor link
            return {"data": [RECORDS[2], RECORDS[1]], "meta": {"total": self.total}, "links": {}}  # B repeated
        doi = path[len("/dois/"):].lower()
        if doi == A:
            return {"data": {"attributes": {"citationCount": 2}, "relationships": {"citations": {"data": [
                {"id": "10.1234/ARTICLE-X", "type": "dois"}, {"id": C, "type": "dois"}]}}}}
        return None

    def events(self, path, params):
        """DataCite ``/events`` for dataset A: a Crossref reference, a metadata relation and a usage event to ignore.

        Args:
            path: The request path.
            params: The query parameters.

        Returns:
            One page of events.
        """
        assert params["doi"] == A
        return {"data": [
            {"attributes": {"subj-id": "https://doi.org/10.1234/article-x", "obj-id": f"https://doi.org/{A}",
                            "relation-type-id": "references", "source-id": "crossref"}},
            {"attributes": {"subj-id": f"https://doi.org/{A}", "obj-id": f"https://doi.org/{C}",
                            "relation-type-id": "is-referenced-by", "source-id": "datacite-related"}},
            {"attributes": {"subj-id": "https://api.datacite.org/reports/1", "obj-id": f"https://doi.org/{A}",
                            "relation-type-id": "total-resolutions-regular", "source-id": "datacite-resolution"}},
        ], "links": {}}

    # Scholexplorer
    def scholix(self, path, params):
        """Scholexplorer ``/v3/Links`` for a dataset.

        Fails for DOIs in ``scholix_fail`` and returns nothing when
        ``scholix_empty`` is set.

        Args:
            path: The request path.
            params: The query parameters, with ``targetPid``.

        Returns:
            One page of Scholix links.

        Raises:
            citations.http.HttpError: For a DOI in ``scholix_fail``.
        """
        doi = params["targetPid"]
        if doi in self.scholix_fail:
            raise HttpError("HTTP 503")
        links = []
        if not self.scholix_empty:
            if doi == A:
                links = [
                    self._link("IsRelatedTo", "cites", "doi", "10.1234/article-x", "Article X"),
                    self._link("IsRelatedTo", "HasAmongTopNSimilarDocuments", "doi", C, "Dataset C"),
                    self._link("IsRelatedTo", "IsSourceOf", "doi", "10.1234/derived", "Derived"),
                ]
            elif doi == B:
                links = [
                    self._link("IsRelatedTo", "cites", "doi", "10.1234/old-paper", "Old paper", "2015"),
                    # A preprint and the article it became: one work, counted once, as the article.
                    self._link("IsRelatedTo", "cites", "doi", "10.1234/sea-ice-preprint", SEA_ICE, "2021"),
                    self._link("IsRelatedTo", "cites", "doi", "10.1234/sea-ice-paper", SEA_ICE, "2022"),
                ]
        return {"totalLinks": len(links), "totalPages": 1 if links else 0, "result": links}

    @staticmethod
    def _link(name, subtype, scheme, ident, title, date="2021-03-01"):
        """One Scholix link with its citing work.

        Args:
            name: The relationship name.
            subtype: The relationship subtype.
            scheme: The citing work's identifier scheme.
            ident: The citing work's identifier.
            title: The citing work's title.
            date: The citing work's publication date.

        Returns:
            The link.
        """
        return {"RelationshipType": {"Name": name, "SubType": subtype},
                "source": {"Identifier": [{"ID": ident, "IDScheme": scheme}], "Title": title, "PublicationDate": date,
                           "Type": "publication", "Publisher": [{"name": "Journal"}], "Creator": [{"name": "Smith, A."}]}}

    # Overton
    def overton_set(self, path, data):
        """Overton ``generate_id_set.php``: create the DOI set.

        Args:
            path: The request path.
            data: The form data, with the inventory's DOIs.

        Returns:
            The set's id.
        """
        assert A in data["dois"]
        return {"set": "set:1"}

    def overton_docs(self, path, params):
        """Overton ``documents.php``: one policy document citing datasets A and B.

        Args:
            path: The request path.
            params: The query parameters.

        Returns:
            One page of documents.
        """
        return {"results": [{
            "title": "A policy", "published_on": "2023-01-01", "document_url": "https://gov.example/policy.pdf",
            "source": {"title": "UK Government"}, "authors": ["Department X"],
            "highlights": [{"type": "references", "doi": A}, {"type": "references", "doi": B.upper()}],
        }], "query": {"current_page": 1, "pages": 1, "next_page_url": None}}

    # Crossref
    def datacitations(self, path, params):
        """Crossref ``/beta/datacitations``: one supplement link for dataset A.

        Args:
            path: The request path.
            params: The query parameters, with ``object-id``.

        Returns:
            One page of data citations.
        """
        items = []
        if params["object-id"] == A:
            items = [{"relation": "is_part_of", "subject": {"id": "10.1234/article-z", "type": "journal-article"},
                      "object": {"id": A}}]
        return {"status": "ok", "message": {"total-results": len(items), "next-page": None, "items": items}}

    def crossref_works(self, path, params):
        """Crossref ``/works/{doi}`` for the citing works it knows.

        Args:
            path: The request path.
            params: The query parameters.

        Returns:
            The work's record, or None (404) for a DOI it does not know.

        Raises:
            citations.http.HttpError: For a DOI in ``crossref_fail``.
        """
        doi = path[len("/works/"):].lower()
        if doi in self.crossref_fail:
            raise HttpError("HTTP 503")
        known = {"10.1234/article-x": [2021, 5, 1], "10.1234/meta-paper": [2020], "10.1234/article-z": [2022, 2],
                 "10.1234/old-paper": [2015], "10.1234/sea-ice-preprint": [2021], "10.1234/sea-ice-paper": [2022]}
        if doi not in known:
            return None
        title = SEA_ICE if doi.startswith("10.1234/sea-ice-") else doi.split("/")[1].title()
        kind = "posted-content" if doi.endswith("-preprint") else "journal-article"
        return {"message": {"title": [title], "type": kind, "issued": {"date-parts": [known[doi]]},
                            "container-title": ["Journal X"], "publisher": "Pub", "author": [{"given": "Ann", "family": "Smith"}]}}

    def client(self):
        """A fake client that answers from this world's APIs.

        Returns:
            A `conftest.FakeClient`.
        """
        return FakeClient({
            ("api.datacite.org", "/dois"): self.dois,
            ("api.datacite.org", "/events"): self.events,
            ("api.scholexplorer.openaire.eu", "/v3/Links"): self.scholix,
            ("app.overton.io", "/generate_id_set.php"): self.overton_set,
            ("app.overton.io", "/documents.php"): self.overton_docs,
            ("api.crossref.org", "/beta/datacitations"): self.datacitations,
            ("api.crossref.org", "/works/"): self.crossref_works,
        })


class FakeFormatter:
    """A stand-in for DOI content negotiation that formats a citation for any DOI."""

    class Response:
        """A 200 response with a citation as its body."""

        def __init__(self, text):
            """Create the response.

            Args:
                text: The body.
            """
            self.status_code, self.text, self.encoding = 200, text, None

    def get(self, url, headers=None, timeout=None):
        """Answer a content-negotiation request with a citation for the DOI.

        Args:
            url: The ``doi.org`` URL.
            headers: Ignored.
            timeout: Ignored.

        Returns:
            A `FakeFormatter.Response`.
        """
        doi = url.split("doi.org/", 1)[1]
        return self.Response(f"Smith, A. (2021). A formatted citation for {doi}. Journal X.")


@pytest.fixture(autouse=True)
def no_network_formatter(monkeypatch):
    """Make every test in this module format citations with `FakeFormatter`, never the network."""
    monkeypatch.setattr(citation_text, "_session", lambda: FakeFormatter())


def run_all(con, settings, world, sources=("datacite", "scholexplorer", "overton", "crossref")):
    """Run every stage against a fake world, checking the stages that must succeed.

    Args:
        con: The store connection.
        settings: The test settings.
        world: The fake APIs.
        sources: The sources to harvest.

    Returns:
        ``(statuses, published)``: each source's harvest status, and the publish
        status.
    """
    client = world.client()
    ctx = make_ctx(con, client, settings)
    assert run_inventory(con, client, settings.client_id) == "success"
    statuses = {s: run_harvest(ctx, s) for s in sources}
    assert run_works(con, client, settings) in ("success", "partial")
    assert run_merge(con, settings, today="2026-10-11") == "success"
    return statuses, run_publish(con, settings)


def read_csv(path, encoding="utf-8"):
    """Read a CSV file as a list of dicts.

    Args:
        path: The file.
        encoding: Its encoding; ``"utf-8-sig"`` for a file with a BOM.

    Returns:
        The rows.
    """
    with open(path, encoding=encoding, newline="") as handle:
        return list(csv.DictReader(handle))


def test_full_run(con, settings):
    """A full run publishes the expected links, datasets, works, manifest and v3 files.

    Covers merging one link found by two sources, the most specific relation
    winning, dataset links, exclusions, outgoing relations being dropped,
    ISO dates, the Crossref work-type vocabulary, link citations for works with
    no metadata, the manifest's file hashes, and the v3 files' columns.
    """
    statuses, published = run_all(con, settings, World())
    assert set(statuses.values()) == {"success"}
    assert published == "success"

    links = {(r["data_doi"], r["citing_id"]): r for r in read_csv(settings.v4_dir / "links.csv")}
    x = links[(A, "10.1234/article-x")]
    assert x["relation_class"] == "citation" and x["counted"] == "true"
    assert json.loads(x["sources"]) == ["datacite:crossref", "scholexplorer"]   # one link, both sources
    # DataCite says C references A, Scholexplorer says they are similar: citation wins, then it is a dataset link,
    # and counted, as DataCite's citationCount counts it.
    assert links[(A, C)]["relation_class"] == "dataset-link" and links[(A, C)]["counted"] == "true"
    # Another NERC dataset documenting a dataset is a dataset link too, but not a citation: not counted.
    assert links[(B, A)]["relation_class"] == "dataset-link" and links[(B, A)]["counted"] == "false"
    assert links[(A, "10.1234/meta-paper")]["sources"] == '["datacite:metadata"]'
    assert links[(A, "https://example.org/docs/a.zip")]["relation_class"] == "documentation"
    assert links[(A, "10.1234/article-z")]["relation_class"] == "supplement"
    old = links[(B, "10.1234/old-paper")]
    assert old["status"] == "excluded" and old["exclusion_reason"] == "predates-data"
    assert (A, "10.9999/outgoing") not in links and (A, "10.1234/derived") not in links
    # A preprint beside the article it became: the article counts, the preprint is published as excluded.
    assert links[(B, "10.1234/sea-ice-paper")]["counted"] == "true"
    preprint = links[(B, "10.1234/sea-ice-preprint")]
    assert preprint["status"] == "excluded" and preprint["exclusion_reason"] == "same-work" and preprint["counted"] == "false"
    assert {k for k in links if k[1] == "https://gov.example/policy.pdf"} == {(A, "https://gov.example/policy.pdf"),
                                                                              (B, "https://gov.example/policy.pdf")}

    datasets = {r["doi"]: r for r in read_csv(settings.v4_dir / "datasets.csv")}
    assert len(datasets) == 3                       # the repeated record of B is dropped
    assert datasets[A]["data_centre"] == "NGDC" and datasets[A]["counted_citations"] == "5"   # dataset C's citation included
    assert datasets[A]["first_cited"] == "2018"   # dataset C, two years older, cites it: not excluded as pre-dating
    assert datasets[B]["excluded_links"] == "2" and datasets[B]["counted_citations"] == "2"   # the article and the policy

    works = {r["citing_id"]: r for r in read_csv(settings.v4_dir / "works.csv")}
    assert works["10.1234/article-x"]["issued"] == "2021-05-01" and works["10.1234/article-x"]["issued_precision"] == "day"
    assert works[C]["metadata_source"] == "inventory"
    assert works["https://gov.example/policy.pdf"]["title"] == "A policy"
    # One vocabulary: Crossref's. Overton policy documents are reports.
    assert works["10.1234/article-x"]["work_type"] == "journal-article"
    assert works["https://gov.example/policy.pdf"]["work_type"] == "report"
    assert works[C]["work_type"] == "dataset"
    # A web page with no metadata gets its link as the citation, not an empty one.
    docs = works["https://example.org/docs/a.zip"]
    assert docs["title"] == "" and docs["citation_text"] == "https://example.org/docs/a.zip"
    assert all(w["citation_text"] for w in works.values())
    assert all("Info not given" not in json.dumps(w) for w in works.values())

    manifest = json.loads((settings.v4_dir / "manifest.json").read_text())
    assert manifest["counts"]["counted_links"] == 7
    assert manifest["counts"]["exclusions"] == {"predates-data": 1, "same-work": 1}
    assert manifest["reconciliation"]["incomplete_datasets"] == 0
    assert manifest["guards"]["problems"] == []
    # Readers fetch the files one by one; the hashes let them check they got one consistent set.
    import hashlib
    assert set(manifest["files"]) == {"datasets.csv", "datasets.json", "links.csv", "links.jsonl", "works.csv",
                                      "works.json", "reconciliation.csv"}
    for name, info in manifest["files"].items():
        data = (settings.v4_dir / name).read_bytes()
        assert info == {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}

    # v3 compatibility: the same 18 columns, counted links only, JSON grouped by data centre.
    v3 = read_csv(settings.v3_dir / "latest_results.csv", encoding="utf-8-sig")
    assert list(v3[0].keys()) == V3_COLUMNS and len(v3) == 7
    assert {r["data_publisher"] for r in v3} == {"National Geoscience Data Centre (NGDC)", "Polar Data Centre (PDC)"}
    assert all(r["date_added"] == "2026-10-11" for r in v3)
    # Only Crossref's data citations found article Z: labelled as the v3 notebooks label them.
    assert {r["publication_doi"]: r["citation_event_source"] for r in v3}["10.1234/article-z"] == "crossref-datacitations"
    grouped = json.loads((settings.v3_dir / "latest_results.json").read_text())
    assert sum(len(v) for v in grouped.values()) == 7
    filtered = read_csv(settings.v3_dir / "filtered_out_df.csv")
    assert sorted(r["pub_doi"] for r in filtered) == ["10.1234/old-paper", "10.1234/sea-ice-preprint"]   # the excluded links


def test_first_seen_survives_and_seeds_from_v3(con, settings):
    """A fresh store takes first-seen dates from v3's ``date_added``; new links get today's date."""
    settings.v3_dir.mkdir(parents=True)
    with open(settings.v3_dir / "latest_results.csv", "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=V3_COLUMNS)
        writer.writeheader()
        writer.writerow({"data_doi": A, "publication_doi": "10.1234/ARTICLE-X", "date_added": "2025-10-15"})
    run_all(con, settings, World())
    links = {(r["data_doi"], r["citing_id"]): r for r in read_csv(settings.v4_dir / "links.csv")}
    assert links[(A, "10.1234/article-x")]["first_seen"] == "2025-10-15"
    assert links[(A, "10.1234/meta-paper")]["first_seen"] == "2026-10-11"


def test_failed_source_blocks_publishing_and_keeps_results(con, settings):
    """A failed required source blocks publishing and leaves the published files alone; the next run resumes it."""
    world = World()
    run_all(con, settings, world)
    before = (settings.v4_dir / "links.csv").read_text()

    world.scholix_fail = {A, B, C}
    client = world.client()
    assert run_harvest(make_ctx(con, client, settings), "scholexplorer") == "partial"
    assert run_works(con, client, settings) == "success"
    assert run_merge(con, settings) == "success"
    assert run_publish(con, settings) == "blocked"
    assert (settings.v4_dir / "links.csv").read_text() == before
    assert "scholexplorer" in db.latest_run(con, "publish")["message"]

    # The next run resumes the same harvest and only retries what failed.
    world.scholix_fail = set()
    client = world.client()
    partial_run = db.latest_run(con, "harvest", "scholexplorer")["run_id"]
    assert run_harvest(make_ctx(con, client, settings), "scholexplorer") == "success"
    assert db.good_run(con, "scholexplorer")["good_run_id"] == partial_run
    assert run_merge(con, settings) == "success"
    assert run_publish(con, settings) == "success"


def test_a_harvest_that_loses_most_rows_is_rejected(con, settings):
    """A harvest that loses most of its links is rejected, the previous harvest stays in use, and publishing is blocked."""
    world = World()
    run_all(con, settings, world)
    good = db.good_run(con, "scholexplorer")["good_run_id"]
    world.scholix_empty = True
    assert run_harvest(make_ctx(con, world.client(), settings), "scholexplorer") == "rejected"
    assert db.good_run(con, "scholexplorer")["good_run_id"] == good       # the previous harvest is still used
    assert run_publish(con, settings) == "blocked"


def test_a_real_drop_can_be_accepted(con, settings):
    """``accept_drop`` lets a real drop through, for the harvest and for publishing, and the manifest records it."""
    world = World()
    run_all(con, settings, world)
    world.scholix_empty = True
    ctx = make_ctx(con, world.client(), settings)
    assert run_harvest(ctx, "scholexplorer") == "rejected"

    settings.accept_drop = frozenset({"scholexplorer"})
    assert run_harvest(ctx, "scholexplorer") == "success"
    latest = db.latest_run(con, "harvest", "scholexplorer")
    assert db.good_run(con, "scholexplorer")["good_run_id"] == latest["run_id"]
    assert json.loads(latest["details"])["accepted_drop"]["rows"] == 0
    assert run_works(con, world.client(), settings) == "success"
    assert run_merge(con, settings) == "success"

    # The published links fell too; that is accepted for this source only.
    settings.accept_drop = frozenset()
    assert run_publish(con, settings) == "blocked"
    assert "--accept-drop scholexplorer" in db.latest_run(con, "publish")["message"]
    settings.accept_drop = frozenset({"scholexplorer"})
    assert run_publish(con, settings) == "success"
    manifest = json.loads((settings.v4_dir / "manifest.json").read_text())
    assert any("scholexplorer" in w and "accepted" in w for w in manifest["guards"]["warnings"])
    assert not manifest["guards"]["forced"]


def test_a_partial_harvest_is_resumed_by_next_weeks_run(con, settings):
    """A partial harvest seven days old is resumed by the next run, not started again."""
    world = World()
    run_all(con, settings, world)
    world.scholix_fail = {A, B, C}
    assert run_harvest(make_ctx(con, world.client(), settings), "scholexplorer") == "partial"
    partial_run = db.latest_run(con, "harvest", "scholexplorer")["run_id"]
    con.execute("UPDATE runs SET started_at=strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-7 days') WHERE run_id=?",
                (partial_run,))
    con.commit()
    world.scholix_fail = set()
    assert run_harvest(make_ctx(con, world.client(), settings), "scholexplorer") == "success"
    assert db.good_run(con, "scholexplorer")["good_run_id"] == partial_run


def test_a_failed_metadata_lookup_is_retried_next_run(con, settings):
    """A work whose metadata lookup failed uses the source's hint for now and is looked up again next run."""
    world = World()
    world.crossref_fail = {"10.1234/article-x"}
    run_all(con, settings, world)
    work = con.execute("SELECT * FROM works WHERE citing_id='10.1234/article-x'").fetchone()
    assert work["metadata_source"] == "scholexplorer" and work["fetched_at"] is None   # the hint, for now

    world.crossref_fail = set()
    assert run_works(con, world.client(), settings) == "success"
    work = con.execute("SELECT * FROM works WHERE citing_id='10.1234/article-x'").fetchone()
    assert work["metadata_source"] == "crossref" and work["issued"] == "2021-05-01"
    assert work["fetched_at"] is not None


def test_incomplete_inventory_is_not_used(con, settings):
    """An inventory with fewer DOIs than DataCite reports fails and leaves the previous one in place."""
    world = World()
    client = world.client()
    assert run_inventory(con, client, settings.client_id) == "success"
    world.total = 4                                    # DataCite says 4, we can only find 3
    assert run_inventory(con, world.client(), settings.client_id) == "failed"
    assert con.execute("SELECT COUNT(*) FROM datasets").fetchone()[0] == 3
    assert "4" in db.latest_run(con, "inventory")["message"]


def test_overton_without_key_is_skipped_not_failed(con, settings):
    """Without an Overton key, Overton is skipped and publishing goes ahead with a warning."""
    settings.overton_api_key = None
    world = World()
    statuses, published = run_all(con, settings, world)
    assert statuses["overton"] == "skipped"
    assert published == "success"                      # optional source: a warning, not a block
    manifest = json.loads((settings.v4_dir / "manifest.json").read_text())
    assert any("overton" in w for w in manifest["guards"]["warnings"])

def test_v3_files_keep_the_v3_pipelines_types(con, settings):
    """The v3 files keep the v3 pipeline's types, placeholders, columns and encodings.

    The EDS citation API reads ``Results/v3``, so this checks v3's float year,
    its placeholders (never empty), unpadded dates, the BOM on
    ``latest_results.csv`` only, the 14 filtered columns, and one-line JSON.
    """
    from citations.publish import V3_FILTERED_COLUMNS, write_v3

    data = {
        "datasets": [{"doi": A, "data_centre": "NGDC", "data_centre_name": "National Geoscience Data Centre (NGDC)",
                      "publisher": NGDC, "title": None, "publication_year": 2020, "authors": []}],
        "works": [{"citing_id": "https://example.org/page", "title": None, "work_type": None, "container_title": None,
                   "publisher": None, "issued": "2021", "authors": [], "citation_text": "https://example.org/page"},
                  {"citing_id": "10.1234/old", "title": "Old", "work_type": "journal-article", "container_title": "J",
                   "publisher": "P", "issued": "2015-03", "authors": [{"given": "Ann", "family": "Smith"}],
                   "citation_text": "Smith (2015). Old."}],
        "links": [{"data_doi": A, "citing_id": "https://example.org/page", "citing_id_type": "url", "counted": True,
                   "status": "included", "relation_type": "IsCitedBy", "sources": ["datacite:metadata"],
                   "first_seen": "2026-10-01", "exclusion_reason": None},
                  {"data_doi": A, "citing_id": "10.1234/old", "citing_id_type": "doi", "counted": False,
                   "status": "excluded", "relation_type": "IsCitedBy", "sources": ["scholexplorer"],
                   "first_seen": "2026-10-01", "exclusion_reason": "predates-data"}],
    }
    write_v3(settings, data)

    raw = (settings.v3_dir / "latest_results.csv").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")                                    # BOM, as v3 wrote it
    row = read_csv(settings.v3_dir / "latest_results.csv", encoding="utf-8-sig")[0]
    assert row["data_publication_year"] == "2020.0"
    assert row["data_title"] == "No title given"
    assert row["publication_title"] == row["pub_publisher"] == row["publication_type"] == "Info not given"
    assert row["publication_date"] == "2021"                                     # dates are not padded

    raw = (settings.v3_dir / "filtered_out_df.csv").read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")                                # no BOM, as v3 wrote it
    filtered = read_csv(settings.v3_dir / "filtered_out_df.csv")
    assert list(filtered[0]) == V3_FILTERED_COLUMNS and len(V3_FILTERED_COLUMNS) == 14
    assert filtered[0]["data_publication_year"] == "2020.0" and filtered[0]["pub_date"] == "2015-03"

    text = (settings.v3_dir / "latest_results.json").read_text(encoding="utf-8")
    assert "\n" not in text                                                    # one line
    record = json.loads(text)["National Geoscience Data Centre (NGDC)"][0]
    assert isinstance(record["data_publication_year"], float)
    assert None not in (record["data_title"], record["publication_title"], record["pub_publisher"],
                        record["publication_type"], record["PubCitationStr"])
