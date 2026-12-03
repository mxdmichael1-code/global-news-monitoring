"""Offline fallback, cache/version, and virtual rate-limit tests."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.schemas import SearchResult
from app.services.crawler import (
    CrawlBatchResult,
    CrawlPageResult,
    CrawlValidator,
    PerDomainRateLimiter,
)

from offline_mocks import (
    CountingSearchProvider,
    FakeClock,
    ForbiddenCrawler,
    MockProbe,
    MockWebsite,
    SequenceCrawler,
)


def crawler_settings(path: Path) -> Settings:
    return Settings(
        database_url="sqlite+aiosqlite:///%s" % path,
        retrieval_mode="API_AND_CRAWLER",
        scheduler_enabled=False,
        crawler_request_delay_seconds=0,
    )


def provider_for(url: str) -> CountingSearchProvider:
    return CountingSearchProvider(
        "offline-search",
        [
            SearchResult(
                title="Offline source update",
                url=url,
                snippet="Discovery signal only.",
                sourceName="Offline Source",
                provider="offline-search",
                retrievalConfidence=0.85,
            )
        ],
    )


def crawl_batch(
    url: str,
    status_code: int,
    etag: str,
    body: bytes = b"",
    last_modified: str = "Sat, 01 Aug 2026 10:00:00 GMT",
) -> CrawlBatchResult:
    return CrawlBatchResult(
        pages=(
            CrawlPageResult(
                requested_url=url,
                final_url=url,
                status_code=status_code,
                headers={
                    "content-type": "text/html",
                    "etag": etag,
                    "last-modified": last_modified,
                },
                body=body,
                redirects=(),
                not_modified=status_code == 304,
                validator=CrawlValidator(etag=etag, last_modified=last_modified),
                error=None,
            ),
        ),
        skipped=(),
        budget_exhausted=False,
    )


def create_qualified_source(client: TestClient, provider: CountingSearchProvider):
    response = client.post(
        "/api/v1/discovery/search",
        json={
            "query": "offline source update",
            "provider": provider.name,
            "qualify": True,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["sources"][0]


def test_robots_change_switches_to_api_without_deleting_source_or_crawling(
    tmp_path: Path,
):
    website = MockWebsite(
        domain="example.com",
        robots_txt="User-agent: *\nAllow: /",
        status_code=200,
        headers={"content-type": "text/html"},
        content="Public source content with sufficient evidence. " * 10,
    )
    probe = MockProbe(website.routes())
    provider = provider_for(website.url)
    crawler = ForbiddenCrawler()
    app = create_app(
        crawler_settings(tmp_path / "fallback.db"),
        providers=[provider],
        probe_client=probe,
        compliant_crawler=crawler,
    )

    with TestClient(app) as client:
        source = create_qualified_source(client, provider)
        assert source["retrievalMethod"] == "crawler"

        robots_url = "%s/robots.txt" % website.origin
        probe.routes[robots_url] = probe.routes[robots_url].__class__(
            status_code=200,
            final_url=robots_url,
            headers={"content-type": "text/plain"},
            body=b"User-agent: *\nDisallow: /",
            redirects=[],
        )
        switched = client.post("/api/v1/sources/%s/preflight" % source["id"])
        assert switched.status_code == 200, switched.text
        assert switched.json()["retrievalMethod"] == "search_api"

        stored = client.get("/api/v1/sources")
        history = client.get("/api/v1/sources/%s/history" % source["id"])

    assert len(stored.json()) == 1
    assert stored.json()[0]["id"] == source["id"]
    assert [item["newMethod"] for item in history.json()][:2] == [
        "search_api",
        "crawler",
    ]
    assert len(provider.calls) == 1
    assert crawler.calls == []


def test_http_304_stores_nothing_and_modified_versions_preserve_prior_metadata(
    tmp_path: Path,
):
    website = MockWebsite(
        domain="example.com",
        robots_txt="User-agent: *\nAllow: /",
        status_code=200,
        headers={"content-type": "text/html"},
        content="Public source content with sufficient evidence. " * 10,
    )
    provider = provider_for(website.url)
    probe = MockProbe(website.routes())
    crawler = SequenceCrawler(
        [
            crawl_batch(website.url, 304, '"abc123"'),
            crawl_batch(
                website.url,
                200,
                '"xyz789"',
                b"<html><title>Version one</title><body>public v1</body></html>",
            ),
            crawl_batch(
                website.url,
                200,
                '"next456"',
                b"<html><title>Version two</title><body>public v2</body></html>",
            ),
        ]
    )
    app = create_app(
        crawler_settings(tmp_path / "cache.db"),
        providers=[provider],
        probe_client=probe,
        compliant_crawler=crawler,
    )

    with TestClient(app) as client:
        source = create_qualified_source(client, provider)

        unchanged = client.post("/api/v1/sources/%s/retrieve" % source["id"])
        assert unchanged.status_code == 200, unchanged.text
        assert unchanged.json()["contentAvailable"] is False
        assert unchanged.json()["metadata"]["notModified"] is True
        assert client.get("/api/v1/documents").json() == []

        first = client.post("/api/v1/sources/%s/retrieve" % source["id"])
        second = client.post("/api/v1/sources/%s/retrieve" % source["id"])
        documents = client.get("/api/v1/documents").json()
        stored_source = client.get("/api/v1/sources/%s" % source["id"]).json()

    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert len(documents) == 2
    assert {document["title"] for document in documents} == {
        "Version one",
        "Version two",
    }
    assert len({document["contentHash"] for document in documents}) == 2
    assert all(document["content"] is None for document in documents)
    assert all(
        document["metadataJson"]["fullContentPersisted"] is False
        for document in documents
    )
    assert stored_source["etag"] == '"next456"'
    assert len(crawler.calls) == 3


@pytest.mark.asyncio
async def test_one_hundred_tasks_are_serialized_at_ten_requests_per_minute():
    clock = FakeClock()
    limiter = PerDomainRateLimiter(
        minimum_interval_seconds=6.0,
        clock=clock,
        sleeper=clock.sleep,
    )

    for index in range(100):
        await limiter.wait_for_slot("https://example.com/page/%d" % index)

    assert len(clock.sleeps) == 99
    assert clock.sleeps == [6.0] * 99
    assert clock.value == 594.0


@pytest.mark.asyncio
async def test_rate_limiter_does_not_block_unrelated_domains():
    clock = FakeClock()
    limiter = PerDomainRateLimiter(6.0, clock=clock, sleeper=clock.sleep)

    await limiter.wait_for_slot("https://one.example/a")
    await limiter.wait_for_slot("https://two.example/a")
    await limiter.wait_for_slot("https://one.example/b")

    assert clock.sleeps == [6.0]
