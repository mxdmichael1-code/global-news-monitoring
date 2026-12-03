"""Offline storage, provenance, and failure-isolation tests.

These tests exercise only existing product behavior.  All provider and website
I/O is simulated, while the autouse socket tripwire in ``conftest.py`` proves
that none of the scenarios can silently fall through to the internet.
"""

import json
import sqlite3
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.schemas import SearchResult
from app.search.providers import ConfiguredJsonSearchProvider

from offline_mocks import (
    CountingSearchProvider,
    FakeSource,
    ForbiddenCrawler,
    ForbiddenProbe,
    MockProbe,
    MockWebsite,
)


def offline_settings(path: Path, mode: str = "API_ONLY") -> Settings:
    return Settings(
        database_url="sqlite+aiosqlite:///%s" % path,
        retrieval_mode=mode,
        scheduler_enabled=False,
        crawler_request_delay_seconds=0,
    )


def search_result(
    url: str = "https://example.com/news/update",
    *,
    title: str = "Offline public policy update",
) -> SearchResult:
    return SearchResult(
        title=title,
        url=url,
        snippet="A mocked discovery signal, not a verified fact.",
        sourceName="Offline Public Source",
        provider="offline-search",
        retrievalConfidence=0.87,
    )


def run_strategy(client: TestClient, provider: str, estimated_cost: float = 0):
    generated = client.post(
        "/api/v1/search-strategies/generate",
        json={
            "topic": "offline policy monitoring",
            "geographies": ["Europe"],
            "industries": ["Semiconductors"],
            "frequency": "daily",
            "maxQueries": 1,
        },
    )
    assert generated.status_code == 201, generated.text
    return client.post(
        "/api/v1/search-strategies/%s/run" % generated.json()[0]["id"],
        json={
            "provider": provider,
            "estimatedCost": estimated_cost,
            "extractEvents": False,
        },
    )


def app_with_results(tmp_path: Path, results):
    provider = CountingSearchProvider("offline-search", results)
    probe = ForbiddenProbe()
    crawler = ForbiddenCrawler()
    app = create_app(
        offline_settings(tmp_path / "pipeline.db"),
        providers=[provider],
        probe_client=probe,
        compliant_crawler=crawler,
    )
    return app, provider, probe, crawler


def malformed_json_app(tmp_path: Path):
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            content=b"{this is not valid JSON",
            request=request,
        )

    http_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = ConfiguredJsonSearchProvider(
        {
            "name": "malformed-json",
            "endpoint": "https://mock-search.invalid/search",
            "resultsPath": "items",
        },
        client=http_client,
    )
    # The application registry owns cleanup in this test even though the
    # MockTransport client was injected explicitly.
    provider._owns_client = True
    probe = ForbiddenProbe()
    crawler = ForbiddenCrawler()
    database_path = tmp_path / "malformed.db"
    app = create_app(
        offline_settings(database_path),
        providers=[provider],
        probe_client=probe,
        compliant_crawler=crawler,
    )
    return app, provider, http_client, requests, probe, crawler, database_path


def test_storage_keeps_metadata_and_attribution_but_not_credentials_or_content(
    tmp_path: Path,
):
    app, provider, probe, crawler = app_with_results(tmp_path, [search_result()])
    provider.api_token = "OFFLINE-SECRET-MUST-NOT-BE-STORED"

    with TestClient(app) as client:
        response = run_strategy(client, provider.name)
        assert response.status_code == 200, response.text
        payload = response.json()
        stored_documents = client.get("/api/v1/documents").json()
        stored_sources = client.get("/api/v1/sources").json()

    document = stored_documents[0]
    assert document["title"] == "Offline public policy update"
    assert document["url"] == "https://example.com/news/update"
    assert document["sourceId"] == stored_sources[0]["id"]
    assert document["retrievalMethod"] == "api_search"
    assert document["content"] is None
    assert document["metadataJson"]["snippet_is_verified_fact"] is False
    serialized = json.dumps(
        {"run": payload, "documents": stored_documents, "sources": stored_sources}
    )
    assert provider.api_token not in serialized
    assert "authorization" not in serialized.lower()
    assert "cookie" not in serialized.lower()
    assert probe.calls == []
    assert crawler.calls == []


def test_unrecognized_sensitive_fields_are_not_persisted(tmp_path: Path):
    database_path = tmp_path / "sensitive-fields.db"
    probe = ForbiddenProbe()
    crawler = ForbiddenCrawler()
    app = create_app(
        offline_settings(database_path),
        providers=[],
        probe_client=probe,
        compliant_crawler=crawler,
    )
    secrets = [
        "credential-value-should-not-persist",
        "authentication-token-should-not-persist",
        "private-user-data-should-not-persist",
        "bypass-result-should-not-persist",
    ]

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/discovery/ingest",
            json={
                "results": [
                    {
                        "title": "Public source metadata",
                        "url": "https://example.com/public",
                        "provider": "offline-search",
                        "credentials": secrets[0],
                        "authenticationToken": secrets[1],
                        "privateUserData": secrets[2],
                        "restrictedContentBypassResult": secrets[3],
                    }
                ]
            },
        )
        assert response.status_code == 201, response.text
        stored = client.get("/api/v1/sources").json()

    serialized = json.dumps(stored)
    database_bytes = database_path.read_bytes()
    assert len(stored) == 1
    for secret in secrets:
        assert secret not in serialized
        assert secret.encode("utf-8") not in database_bytes
    assert probe.calls == []
    assert crawler.calls == []


def test_event_without_source_attribution_fails_schema_validation(tmp_path: Path):
    app, _, _, _ = app_with_results(tmp_path, [])

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/events",
            json={
                "title": "Unattributed event",
                "summary": "This event has no evidence document.",
                "sourceDocuments": [],
            },
        )
        events = client.get("/api/v1/events")

    assert response.status_code == 422
    assert events.status_code == 200
    assert events.json() == []


def test_event_with_unknown_source_document_is_rejected(tmp_path: Path):
    app, _, _, _ = app_with_results(tmp_path, [])

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/events",
            json={
                "title": "Unknown attribution",
                "summary": "The referenced evidence does not exist.",
                "sourceDocuments": ["missing-document-id"],
            },
        )

    assert response.status_code == 404
    assert "source documents were not found" in response.json()["detail"]


def test_event_provenance_resolves_to_source_url_and_retrieval_method(
    tmp_path: Path,
):
    app, provider, _, _ = app_with_results(tmp_path, [search_result()])

    with TestClient(app) as client:
        executed = run_strategy(client, provider.name)
        assert executed.status_code == 200, executed.text
        document = executed.json()["documents"][0]
        created = client.post(
            "/api/v1/events",
            json={
                "title": "Mocked semiconductor policy change",
                "summary": "A structured candidate backed by one discovery document.",
                "eventTypes": ["Policy Change"],
                "countries": ["Japan"],
                "industries": ["Semiconductors"],
                "sourceDocuments": [document["id"]],
                "status": "verified",
            },
        )
        assert created.status_code == 201, created.text
        event = created.json()
        resolved_document = client.get(
            "/api/v1/documents/%s" % event["sourceDocuments"][0]
        )

    assert event["sourceDocuments"] == [document["id"]]
    assert event["status"] == "candidate"
    assert resolved_document.status_code == 200
    assert resolved_document.json()["url"] == "https://example.com/news/update"
    assert resolved_document.json()["retrievalMethod"] == "api_search"
    assert resolved_document.json()["sourceId"] == document["sourceId"]


@pytest.mark.parametrize("status_code", [401, 403])
def test_restricted_source_records_reason_stores_nothing_and_never_crawls(
    tmp_path: Path, status_code: int
):
    website = MockWebsite(
        domain="restricted.example",
        robots_txt="User-agent: *\nAllow: /",
        status_code=status_code,
        headers={"content-type": "text/html"},
        content="restricted response body must never become a document",
    )
    provider = CountingSearchProvider(
        "offline-search", [search_result(website.url)]
    )
    probe = MockProbe(website.routes())
    crawler = ForbiddenCrawler()
    app = create_app(
        offline_settings(tmp_path / "restricted.db", "API_AND_CRAWLER"),
        providers=[provider],
        probe_client=probe,
        compliant_crawler=crawler,
    )

    with TestClient(app) as client:
        discovered = client.post(
            "/api/v1/discovery/search",
            json={
                "query": "restricted source",
                "provider": provider.name,
                "qualify": True,
            },
        )
        assert discovered.status_code == 201, discovered.text
        source = discovered.json()["sources"][0]
        retrieval = client.post("/api/v1/sources/%s/retrieve" % source["id"])
        documents = client.get("/api/v1/documents")

    assert source["accessStatus"] == "restricted"
    assert source["retrievalMethod"] == "search_api"
    assert "direct access is restricted" in source["qualificationReason"]
    assert retrieval.status_code == 409
    assert documents.json() == []
    assert crawler.calls == []
    assert all("Authorization" not in call["headers"] for call in probe.calls)
    assert all("Cookie" not in call["headers"] for call in probe.calls)


def test_empty_api_response_completes_pipeline_without_unsafe_fallback(tmp_path: Path):
    app, provider, probe, crawler = app_with_results(tmp_path, [])

    with TestClient(app) as client:
        response = run_strategy(client, provider.name)
        assert response.status_code == 200, response.text
        payload = response.json()
        logs = client.get("/api/v1/pipeline-runs/%s/logs" % payload["run"]["id"])

    assert payload["run"]["resultsCount"] == 0
    assert payload["sources"] == []
    assert payload["documents"] == []
    assert [entry["stage"] for entry in logs.json()] == [
        "search_strategy",
        "search_api",
        "source_registry",
        "retrieval_routing",
        "document_processing",
    ]
    assert probe.calls == []
    assert crawler.calls == []


def test_malformed_provider_json_is_isolated_and_service_remains_available(
    tmp_path: Path,
):
    app, provider, http_client, requests, probe, crawler, _ = malformed_json_app(
        tmp_path
    )
    with TestClient(app, raise_server_exceptions=False) as client:
        response = run_strategy(client, provider.name)
        health = client.get("/api/v1/health")
        sources = client.get("/api/v1/sources")

    assert response.status_code == 502
    assert response.json() == {"detail": "Search API returned an invalid response"}
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert sources.json() == []
    assert len(requests) == 1
    assert probe.calls == []
    assert crawler.calls == []


def test_direct_discovery_maps_malformed_provider_json_to_safe_502(tmp_path: Path):
    app, provider, _, requests, probe, crawler, _ = malformed_json_app(tmp_path)

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            "/api/v1/discovery/search",
            json={"query": "offline malformed JSON", "provider": provider.name},
        )
        health = client.get("/api/v1/health")
        sources = client.get("/api/v1/sources")

    assert response.status_code == 502
    assert response.json() == {"detail": "Search API returned an invalid response"}
    assert health.status_code == 200
    assert sources.json() == []
    assert len(requests) == 1
    assert probe.calls == []
    assert crawler.calls == []


def test_malformed_provider_json_records_a_failed_pipeline_stage(tmp_path: Path):
    app, provider, http_client, _, _, _, database_path = malformed_json_app(tmp_path)
    with TestClient(app, raise_server_exceptions=False) as client:
        configured = client.put(
            "/api/v1/intelligence/configuration",
            json={
                "objectiveType": "Market Expansion",
                "objective": "Offline malformed-response regression",
                "focus": [],
                "regions": [],
                "industries": [],
                "sourcePreferences": [],
                "budgets": [
                    {
                        "provider": provider.name,
                        "monthlyLimit": 100,
                        "currentUsage": 0,
                        "priority": 1,
                        "allocationPercent": 100,
                    }
                ],
                "explorationRatio": 0.3,
                "supervisorAutoApprove": False,
            },
        )
        assert configured.status_code == 200, configured.text
        response = run_strategy(client, provider.name, estimated_cost=10)
        assert response.status_code == 502

    with sqlite3.connect(database_path) as database:
        logged_stages = database.execute(
            "SELECT stage, status, message, details FROM pipeline_log ORDER BY timestamp"
        ).fetchall()
        completed_at = database.execute(
            "SELECT completed_at FROM search_run ORDER BY started_at DESC LIMIT 1"
        ).fetchone()[0]
        budget_usage = database.execute(
            "SELECT current_usage FROM retrieval_budget WHERE provider = ?",
            (provider.name,),
        ).fetchone()[0]
        ledger_count = database.execute("SELECT COUNT(*) FROM budget_ledger").fetchone()[0]

    failure = next(row for row in logged_stages if row[:2] == ("search_api", "failed"))
    assert failure[2] == "Configured search provider returned an invalid response"
    assert json.loads(failure[3]) == {
        "provider": "malformed-json",
        "failureKind": "invalid_response",
        "errorType": "JSONDecodeError",
    }
    assert completed_at is not None
    assert budget_usage == 0
    assert ledger_count == 0


def test_duplicate_results_share_one_source_and_do_not_break_pipeline(tmp_path: Path):
    duplicates = [
        search_result("https://Example.com/news/?utm_source=offline#top"),
        search_result(
            "https://example.com/news",
            title="Same update from a canonical URL",
        ),
    ]
    app, provider, _, _ = app_with_results(tmp_path, duplicates)

    with TestClient(app) as client:
        response = run_strategy(client, provider.name)
        assert response.status_code == 200, response.text
        payload = response.json()
        history = client.get(
            "/api/v1/sources/%s/history" % payload["sources"][0]["id"]
        )
        assert history.status_code == 200, history.text

    assert payload["run"]["resultsCount"] == 1
    assert len(payload["sources"]) == 1
    assert len(payload["documents"]) == 1
    assert len({item["sourceId"] for item in payload["documents"]}) == 1
    assert payload["documents"][0]["sourceId"] == payload["sources"][0]["id"]
    assert payload["sources"][0]["documentsObserved"] == 1
    assert payload["documents"][0]["metadataJson"]["duplicate_results_collapsed"] == 1
    assert [item["newMethod"] for item in history.json()] == ["search_api"]


def test_canonical_duplicate_results_create_only_one_document(tmp_path: Path):
    duplicates = [
        search_result("https://Example.com/news/?utm_source=offline#top"),
        search_result("https://example.com/news"),
    ]
    app, provider, _, _ = app_with_results(tmp_path, duplicates)

    with TestClient(app) as client:
        response = run_strategy(client, provider.name)
        assert response.status_code == 200, response.text

    assert len(response.json()["documents"]) == 1


def test_repeated_search_does_not_return_previously_seen_information(tmp_path: Path):
    app, provider, _, _ = app_with_results(
        tmp_path,
        [search_result("https://example.com/news/repeatable-update")],
    )

    with TestClient(app) as client:
        first = run_strategy(client, provider.name)
        second = run_strategy(client, provider.name)
        stored = client.get("/api/v1/documents")

    assert first.status_code == 200, first.text
    assert first.json()["run"]["resultsCount"] == 1
    assert len(first.json()["documents"]) == 1
    assert second.status_code == 200, second.text
    assert second.json()["run"]["resultsCount"] == 0
    assert second.json()["documents"] == []
    assert len(stored.json()) == 1


@pytest.mark.parametrize(
    "invalid_result",
    [
        {
            "title": "Local file URL",
            "url": "file:///etc/passwd",
            "provider": "offline-search",
        },
        {
            "title": "Invalid confidence",
            "url": "https://example.com/news",
            "provider": "offline-search",
            "retrievalConfidence": 1.5,
        },
    ],
)
def test_invalid_discovery_metadata_is_rejected_before_storage(
    tmp_path: Path, invalid_result
):
    probe = ForbiddenProbe()
    crawler = ForbiddenCrawler()
    app = create_app(
        offline_settings(tmp_path / "invalid.db"),
        providers=[],
        probe_client=probe,
        compliant_crawler=crawler,
    )

    with TestClient(app) as client:
        response = client.post(
            "/api/v1/discovery/ingest",
            json={"results": [invalid_result], "qualify": True},
        )
        sources = client.get("/api/v1/sources")

    assert response.status_code == 422
    assert sources.json() == []
    assert probe.calls == []
    assert crawler.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("search_usable", "expected_method", "expected_status"),
    [
        (True, "search_api", "verified"),
        (False, "inactive", "inactive"),
    ],
)
async def test_unavailable_source_uses_only_safe_configured_fallback(
    search_usable, expected_method, expected_status
):
    website = MockWebsite(
        domain="unavailable.example",
        robots_txt="User-agent: *\nAllow: /",
        status_code=500,
    )
    source = FakeSource(website.url, search_usable=search_usable)
    from app.services.qualification import SourceQualificationEngine

    report = await SourceQualificationEngine(
        MockProbe(website.routes()), "offline-agent"
    ).qualify(source)

    assert report.access_status.value == "unavailable"
    assert report.decision.method.value == expected_method
    assert report.decision.status.value == expected_status
