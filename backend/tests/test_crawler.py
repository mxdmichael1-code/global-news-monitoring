"""Unit tests for bounded crawling, shared throttling, caching, and denial paths."""

from dataclasses import dataclass
from datetime import datetime, timezone

import pytest

from app.schemas import (
    AccessStatus,
    Availability,
    RetrievalMethod,
    RobotsStatus,
    SourceStatus,
)
from app.services.crawler import (
    CompliantCrawler,
    CrawlValidator,
    PerDomainRateLimiter,
    RateLimitedProbeClient,
)
from app.services.http_probe import ProbeResponse
from app.services.qualification import QualificationReport
from app.services.strategy import StrategyDecision


@dataclass
class FakeSource:
    url: str
    search_usable: bool = True
    etag: str = None
    last_modified_header: str = None


class FakeClock:
    def __init__(self):
        self.value = 0.0
        self.sleeps = []

    def __call__(self):
        return self.value

    async def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.value += seconds


class FakeProbeClient:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = False

    async def get(self, url, headers=None):
        self.calls.append((url, dict(headers or {})))
        return self.responses.pop(0)

    async def aclose(self):
        self.closed = True


class FakeQualifier:
    def __init__(self, report):
        self.report = report
        self.calls = []

    async def qualify(self, source):
        self.calls.append(source.url)
        return self.report


def qualification_report(allowed=True):
    now = datetime.now(timezone.utc)
    method = RetrievalMethod.crawler if allowed else RetrievalMethod.search_api
    return QualificationReport(
        robots_status=RobotsStatus.allowed if allowed else RobotsStatus.blocked,
        robots_checked_at=now,
        access_status=AccessStatus.public,
        access_checked_at=now,
        availability=Availability(),
        content_extraction_possible=allowed,
        decision=StrategyDecision(
            method=method,
            status=SourceStatus.verified,
            reason="fake qualification",
        ),
        checked_at=now,
    )


def response(url, status=200, headers=None, body=b"content"):
    return ProbeResponse(
        status_code=status,
        final_url=url,
        headers=headers or {"content-type": "text/html"},
        body=body,
        redirects=[],
    )


@pytest.mark.asyncio
async def test_rate_limiter_tracks_domains_independently():
    clock = FakeClock()
    limiter = PerDomainRateLimiter(2.0, clock=clock, sleeper=clock.sleep)

    await limiter.wait_for_slot("https://one.example/a")
    await limiter.wait_for_slot("https://two.example/a")
    await limiter.wait_for_slot("https://one.example/b")

    assert clock.sleeps == [2.0]


@pytest.mark.asyncio
async def test_shared_limiter_serializes_outer_qualification_and_crawler_clients():
    url = "https://example.com/a"
    clock = FakeClock()
    limiter = PerDomainRateLimiter(2.0, clock=clock, sleeper=clock.sleep)
    outer_probe = FakeProbeClient([response(url)])
    crawler_probe = FakeProbeClient([response(url)])
    rate_limited_outer = RateLimitedProbeClient(outer_probe, limiter)
    crawler = CompliantCrawler(
        crawler_probe,
        "test-agent",
        max_pages=1,
        minimum_domain_interval_seconds=99,
        qualifier=FakeQualifier(qualification_report(allowed=True)),
        rate_limiter=limiter,
    )

    await rate_limited_outer.get_once(url)
    result = await crawler.crawl(FakeSource(url))

    assert crawler.rate_limiter is limiter
    assert len(result.pages) == 1
    assert clock.sleeps == [2.0]


@pytest.mark.asyncio
async def test_crawler_enforces_page_budget_rate_limit_and_conditionals():
    source = FakeSource(
        "https://example.com/a",
        etag='"old"',
        last_modified_header="Wed, 01 Jul 2026 10:00:00 GMT",
    )
    clock = FakeClock()
    probe = FakeProbeClient(
        [
            response(
                source.url,
                status=304,
                headers={"ETag": '"old"'},
                body=b"",
            ),
            response(
                "https://example.com/b",
                headers={
                    "etag": '"new"',
                    "Last-Modified": "Sat, 01 Aug 2026 10:00:00 GMT",
                },
            ),
        ]
    )
    qualifier = FakeQualifier(qualification_report(allowed=True))
    crawler = CompliantCrawler(
        probe,
        "test-agent",
        max_pages=2,
        minimum_domain_interval_seconds=2.0,
        qualifier=qualifier,
        clock=clock,
        sleeper=clock.sleep,
    )

    result = await crawler.crawl(
        source,
        urls=[source.url, "/b", "/c"],
        validators={
            "/b": CrawlValidator(etag='"b-old"'),
        },
    )

    assert result.budget_exhausted is True
    assert len(result.pages) == 2
    assert qualifier.calls == [source.url, "https://example.com/b"]
    assert len(probe.calls) == 2
    assert probe.calls[0][1] == {
        "If-None-Match": '"old"',
        "If-Modified-Since": "Wed, 01 Jul 2026 10:00:00 GMT",
    }
    assert probe.calls[1][1] == {"If-None-Match": '"b-old"'}
    assert clock.sleeps == [2.0]
    assert result.pages[0].not_modified is True
    assert result.pages[0].body == b""
    assert result.pages[1].validator == CrawlValidator(
        etag='"new"',
        last_modified="Sat, 01 Aug 2026 10:00:00 GMT",
    )


@pytest.mark.asyncio
async def test_crawler_fails_closed_when_qualification_denies_crawling():
    source = FakeSource("https://example.com/a")
    probe = FakeProbeClient([response(source.url)])
    crawler = CompliantCrawler(
        probe,
        "test-agent",
        max_pages=1,
        minimum_domain_interval_seconds=0,
        qualifier=FakeQualifier(qualification_report(allowed=False)),
    )

    result = await crawler.crawl(source)

    assert result.pages == ()
    assert probe.calls == []
    assert result.skipped[0].reason == "qualification_denied_crawler"


@pytest.mark.asyncio
async def test_crawler_never_fetches_a_target_outside_qualified_origin():
    source = FakeSource("https://example.com/a")
    probe = FakeProbeClient([response(source.url)])
    qualifier = FakeQualifier(qualification_report(allowed=True))
    crawler = CompliantCrawler(
        probe,
        "test-agent",
        max_pages=2,
        minimum_domain_interval_seconds=0,
        qualifier=qualifier,
    )

    result = await crawler.crawl(source, urls=["https://other.example/a"])

    assert result.pages == ()
    assert probe.calls == []
    assert qualifier.calls == []
    assert result.skipped[0].reason == "outside_qualified_source_origin"
