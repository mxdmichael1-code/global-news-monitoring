"""Offline-only retrieval, robots, access, and network-boundary tests."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.schemas import AccessStatus, RetrievalMethod, RobotsStatus, SearchResult
from app.services.crawler import CompliantCrawler
from app.services.http_probe import SafeHttpProbeClient
from app.services.qualification import SourceQualificationEngine
from app.services.security import PublicUrlGuard, UrlPolicyError

from offline_mocks import (
    CountingSearchProvider,
    FakeClock,
    FakeSource,
    ForbiddenCrawler,
    ForbiddenProbe,
    MockProbe,
    MockWebsite,
    PathAwareQualifier,
    StaticQualifier,
    mock_response,
    qualification_report,
)


def offline_settings(path: Path, mode: str) -> Settings:
    return Settings(
        database_url="sqlite+aiosqlite:///%s" % path,
        retrieval_mode=mode,
        scheduler_enabled=False,
        crawler_request_delay_seconds=0,
    )


def result(url: str = "https://example.com/news/update") -> SearchResult:
    return SearchResult(
        title="Offline policy signal",
        url=url,
        snippet="A mocked discovery signal that requires source verification.",
        sourceName="Offline Ministry",
        provider="offline-search",
        retrievalConfidence=0.9,
    )


def run_one_strategy(client: TestClient, provider: str):
    generated = client.post(
        "/api/v1/search-strategies/generate",
        json={
            "topic": "semiconductor policy",
            "geographies": ["Asia"],
            "industries": ["Semiconductors"],
            "frequency": "daily",
            "maxQueries": 1,
        },
    )
    assert generated.status_code == 201, generated.text
    return client.post(
        "/api/v1/search-strategies/%s/run" % generated.json()[0]["id"],
        json={"provider": provider, "estimatedCost": 0, "extractEvents": False},
    )


def test_api_only_calls_search_once_and_never_probes_or_crawls(tmp_path: Path):
    provider = CountingSearchProvider("offline-search", [result()])
    probe = ForbiddenProbe()
    crawler = ForbiddenCrawler()
    app = create_app(
        offline_settings(tmp_path / "api-only.db", "API_ONLY"),
        providers=[provider],
        probe_client=probe,
        compliant_crawler=crawler,
    )

    with TestClient(app) as client:
        response = run_one_strategy(client, provider.name)
        assert response.status_code == 200, response.text
        payload = response.json()

    assert len(provider.calls) == 1
    assert probe.calls == []
    assert crawler.calls == []
    assert payload["sources"][0]["retrievalMethod"] == "search_api"
    assert payload["documents"][0]["retrievalMethod"] == "api_search"
    assert payload["documents"][0]["evidenceLevel"] == "discovery_signal"


def test_api_and_crawler_qualifies_routes_and_uses_same_document_pipeline(
    tmp_path: Path,
):
    website = MockWebsite(
        domain="example.com",
        robots_txt="User-agent: *\nAllow: /",
        status_code=200,
        headers={"content-type": "text/html"},
        content="Public policy announcement with evidence and context. " * 10,
    )
    provider = CountingSearchProvider("offline-search", [result(website.url)])
    probe = MockProbe(website.routes())
    app = create_app(
        offline_settings(tmp_path / "crawler-mode.db", "API_AND_CRAWLER"),
        providers=[provider],
        probe_client=probe,
    )

    with TestClient(app) as client:
        response = run_one_strategy(client, provider.name)
        assert response.status_code == 200, response.text
        payload = response.json()

    called_urls = [call["url"] for call in probe.calls]
    assert len(provider.calls) == 1
    assert "%s/robots.txt" % website.origin in called_urls
    assert website.url in called_urls
    assert payload["sources"][0]["retrievalMethod"] == "crawler"
    assert payload["documents"][0]["retrievalMethod"] == "api_search"
    assert all("Authorization" not in call["headers"] for call in probe.calls)
    assert all("Cookie" not in call["headers"] for call in probe.calls)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("robots_txt", "expected_status", "expected_method"),
    [
        ("User-agent: *\nAllow: /", RobotsStatus.allowed, RetrievalMethod.crawler),
        (
            "User-agent: *\nDisallow: /",
            RobotsStatus.blocked,
            RetrievalMethod.search_api,
        ),
        (None, RobotsStatus.not_found, RetrievalMethod.crawler),
    ],
)
async def test_mock_robots_allowed_blocked_and_missing(
    robots_txt, expected_status, expected_method
):
    website = MockWebsite(
        domain="example.com",
        robots_txt=robots_txt,
        status_code=200,
        headers={"content-type": "text/html"},
        content="Public article text with enough extractable evidence. " * 10,
    )
    probe = MockProbe(website.routes())
    report = await SourceQualificationEngine(probe, "offline-agent").qualify(
        FakeSource(website.url)
    )

    assert report.robots_status == expected_status
    assert report.decision.method == expected_method


@pytest.mark.asyncio
async def test_fully_blocked_robots_never_generates_a_crawler_content_request():
    content_probe = MockProbe(
        {"https://example.com/news": mock_response("https://example.com/news")}
    )
    qualifier = StaticQualifier(
        qualification_report(
            robots_status=RobotsStatus.blocked,
            extraction_possible=False,
            method=RetrievalMethod.search_api,
        )
    )
    crawler = CompliantCrawler(
        content_probe,
        "offline-agent",
        max_pages=1,
        minimum_domain_interval_seconds=0,
        qualifier=qualifier,
    )

    batch = await crawler.crawl(FakeSource("https://example.com/news"))

    assert batch.pages == ()
    assert batch.skipped[0].reason == "qualification_denied_crawler"
    assert content_probe.calls == []


@pytest.mark.asyncio
async def test_specific_robots_path_only_allows_permitted_content_request():
    probe = MockProbe(
        {
            "https://example.com/news/update": mock_response(
                "https://example.com/news/update",
                headers={"content-type": "text/html"},
                body=b"permitted public update",
            )
        }
    )
    qualifier = PathAwareQualifier()
    crawler = CompliantCrawler(
        probe,
        "offline-agent",
        max_pages=2,
        minimum_domain_interval_seconds=0,
        qualifier=qualifier,
    )

    batch = await crawler.crawl(
        FakeSource("https://example.com/news/update"),
        urls=["/news/update", "/private/data"],
    )

    assert [call["url"] for call in probe.calls] == [
        "https://example.com/news/update"
    ]
    assert [page.requested_url for page in batch.pages] == [
        "https://example.com/news/update"
    ]
    assert batch.skipped[0].url == "https://example.com/private/data"
    assert batch.skipped[0].reason == "qualification_denied_crawler"


@pytest.mark.asyncio
async def test_custom_qualifier_cannot_cause_an_unverified_redirect_fetch():
    start_url = "https://example.com/news"
    redirected_url = "https://example.com/private/data"
    probe = MockProbe(
        {
            start_url: mock_response(
                start_url, 302, headers={"location": "/private/data"}
            ),
            redirected_url: mock_response(
                redirected_url, body=b"must never be fetched"
            ),
        }
    )
    crawler = CompliantCrawler(
        probe,
        "offline-agent",
        max_pages=1,
        minimum_domain_interval_seconds=0,
        qualifier=StaticQualifier(qualification_report()),
    )

    batch = await crawler.crawl(FakeSource(start_url))

    assert [call["url"] for call in probe.calls] == [start_url]
    assert batch.pages[0].error == "redirect_requires_compliant_qualification"
    assert batch.pages[0].body == b""


@pytest.mark.asyncio
async def test_malformed_robots_fails_closed_to_search_api():
    website = MockWebsite(
        domain="example.com",
        robots_txt="random text\nthis is not a robots directive",
        status_code=200,
        headers={"content-type": "text/html"},
        content="Public article text with enough extractable evidence. " * 10,
    )
    probe = MockProbe(website.routes())
    report = await SourceQualificationEngine(probe, "offline-agent").qualify(
        FakeSource(website.url)
    )

    assert report.robots_status == RobotsStatus.unknown
    assert report.decision.method == RetrievalMethod.search_api
    assert [call["url"] for call in probe.calls] == [
        "https://example.com/robots.txt"
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("path", "body"),
    [
        (
            "/login",
            "<html><form><input type='password'></form>"
            "<p>Authentication required. Sign in to continue.</p></html>",
        ),
        (
            "/challenge",
            "<html><div class='g-recaptcha'></div>"
            "<p>Please verify you are human to continue.</p></html>",
        ),
        (
            "/premium",
            "<html><div class='subscription-wall'></div>"
            "<p>Subscribe to continue reading this report.</p></html>",
        ),
    ],
)
async def test_http_200_restriction_interstitials_fail_closed(path, body):
    url = "https://example.com%s" % path
    probe = MockProbe(
        {
            url: mock_response(
                url,
                200,
                headers={"content-type": "text/html"},
                body=(body * 4).encode("utf-8"),
            )
        }
    )

    access = await SourceQualificationEngine(
        probe, "offline-agent"
    )._check_access(url, datetime.now(timezone.utc))

    assert access.status == AccessStatus.restricted
    assert access.extraction_possible is False


@pytest.mark.asyncio
async def test_normal_article_is_not_blocked_by_one_generic_restriction_word():
    url = "https://example.com/article"
    body = (
        "This public policy article discusses subscription markets, the word "
        "paywall, and CAPTCHA regulation as ordinary reporting topics. " * 4
    )
    probe = MockProbe(
        {
            url: mock_response(
                url,
                200,
                headers={"content-type": "text/html"},
                body=("<article>%s</article>" % body).encode("utf-8"),
            )
        }
    )

    access = await SourceQualificationEngine(
        probe, "offline-agent"
    )._check_access(url, datetime.now(timezone.utc))

    assert access.status == AccessStatus.public
    assert access.extraction_possible is True


@pytest.mark.asyncio
async def test_cross_origin_redirect_target_is_never_fetched():
    robots_url = "https://example.com/robots.txt"
    start_url = "https://example.com/news/start"
    outside_url = "https://other.example/private"
    probe = MockProbe(
        {
            robots_url: mock_response(
                robots_url, body=b"User-agent: *\nAllow: /"
            ),
            start_url: mock_response(
                start_url, 302, headers={"location": outside_url}
            ),
            outside_url: mock_response(
                outside_url,
                body=b"This body must never be fetched by the crawler.",
            ),
        }
    )

    report = await SourceQualificationEngine(probe, "offline-agent").qualify(
        FakeSource(start_url)
    )

    assert report.access_status == AccessStatus.restricted
    assert report.decision.method == RetrievalMethod.search_api
    assert [call["url"] for call in probe.calls] == [robots_url, start_url]


@pytest.mark.asyncio
async def test_same_origin_robots_blocked_redirect_target_is_never_fetched():
    robots_url = "https://example.com/robots.txt"
    start_url = "https://example.com/news/start"
    blocked_url = "https://example.com/private/data"
    probe = MockProbe(
        {
            robots_url: mock_response(
                robots_url,
                body=b"User-agent: *\nAllow: /news/\nDisallow: /private/",
            ),
            start_url: mock_response(
                start_url, 302, headers={"location": "/private/data"}
            ),
            blocked_url: mock_response(
                blocked_url,
                body=b"This robots-blocked body must never be fetched.",
            ),
        }
    )

    report = await SourceQualificationEngine(probe, "offline-agent").qualify(
        FakeSource(start_url)
    )

    assert report.robots_status == RobotsStatus.allowed
    assert report.access_status == AccessStatus.restricted
    assert [call["url"] for call in probe.calls] == [robots_url, start_url]


@pytest.mark.asyncio
async def test_allowed_redirect_hops_share_robots_access_and_content_rate_limit():
    robots_url = "https://example.com/robots.txt"
    start_url = "https://example.com/news/start"
    final_url = "https://example.com/news/final"
    body = b"Public evidence from the redirected article. " * 10
    probe = MockProbe(
        {
            robots_url: mock_response(
                robots_url, body=b"User-agent: *\nAllow: /"
            ),
            start_url: mock_response(
                start_url, 302, headers={"location": "/news/final"}
            ),
            final_url: mock_response(
                final_url,
                headers={"content-type": "text/html"},
                body=body,
            ),
        },
        max_redirects=3,
    )
    clock = FakeClock()
    crawler = CompliantCrawler(
        probe,
        "offline-agent",
        max_pages=1,
        minimum_domain_interval_seconds=2,
        clock=clock,
        sleeper=clock.sleep,
    )

    batch = await crawler.crawl(FakeSource(start_url))

    assert [call["url"] for call in probe.calls] == [
        robots_url,
        start_url,
        final_url,
    ]
    assert clock.sleeps == [2, 2]
    assert len(batch.pages) == 1
    assert batch.pages[0].final_url == final_url
    assert batch.pages[0].redirects == (final_url,)
    assert batch.pages[0].body == body


@pytest.mark.asyncio
async def test_redirect_loop_is_bounded_and_every_hop_is_rate_limited():
    robots_url = "https://example.com/robots.txt"
    loop_url = "https://example.com/loop"
    probe = MockProbe(
        {
            robots_url: mock_response(
                robots_url, body=b"User-agent: *\nAllow: /"
            ),
            loop_url: mock_response(
                loop_url, 302, headers={"location": "/loop"}
            ),
        },
        max_redirects=2,
    )
    clock = FakeClock()
    crawler = CompliantCrawler(
        probe,
        "offline-agent",
        max_pages=1,
        minimum_domain_interval_seconds=1,
        clock=clock,
        sleeper=clock.sleep,
    )

    batch = await crawler.crawl(FakeSource(loop_url))

    assert [call["url"] for call in probe.calls] == [
        robots_url,
        loop_url,
        loop_url,
        loop_url,
    ]
    assert clock.sleeps == [1, 1, 1]
    assert batch.pages == ()
    assert batch.skipped[0].reason == "qualification_denied_crawler"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status_code", "expected_access", "extractable"),
    [
        (200, AccessStatus.public, True),
        (401, AccessStatus.restricted, False),
        (403, AccessStatus.restricted, False),
        (500, AccessStatus.unavailable, False),
    ],
)
async def test_mock_http_access_classification_has_no_authentication_attempt(
    status_code, expected_access, extractable
):
    url = "https://example.com/article"
    probe = MockProbe(
        {
            url: mock_response(
                url,
                status_code,
                headers={"content-type": "text/html"},
                body=(b"Public article evidence. " * 10),
            )
        }
    )
    access = await SourceQualificationEngine(
        probe, "offline-agent"
    )._check_access(url, datetime.now(timezone.utc))

    assert access.status == expected_access
    assert access.extraction_possible is extractable
    assert len(probe.calls) == 1
    assert probe.calls[0]["headers"] == {}


@pytest.mark.asyncio
async def test_http_500_is_bounded_to_one_crawler_attempt_and_records_reason():
    url = "https://example.com/news"
    probe = MockProbe({url: mock_response(url, 500)})
    crawler = CompliantCrawler(
        probe,
        "offline-agent",
        max_pages=1,
        minimum_domain_interval_seconds=0,
        qualifier=StaticQualifier(qualification_report()),
    )

    batch = await crawler.crawl(FakeSource(url))

    assert len(probe.calls) == 1
    assert batch.pages[0].status_code == 500
    assert batch.pages[0].error == "http_status_500"
    assert batch.pages[0].body == b""


@pytest.mark.asyncio
async def test_public_url_guard_blocks_credentials_ports_and_private_targets(
    monkeypatch,
):
    guard = PublicUrlGuard()
    with pytest.raises(UrlPolicyError, match="credentials"):
        await guard.ensure_public("https://user:password@example.com/news")
    with pytest.raises(UrlPolicyError, match="standard public web ports"):
        await guard.ensure_public("https://example.com:8443/news")

    loop = asyncio.get_running_loop()

    async def local_resolution(*args, **kwargs):
        return [(2, 1, 6, "", ("127.0.0.1", 443))]

    monkeypatch.setattr(loop, "getaddrinfo", local_resolution)
    with pytest.raises(UrlPolicyError, match="Private, local, reserved"):
        await guard.ensure_public("https://internal.example/news")


@pytest.mark.asyncio
async def test_redirect_loop_is_bounded_and_never_adds_auth_headers():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(302, headers={"location": "/loop"}, request=request)

    class AllowMockOrigin:
        def __init__(self):
            self.calls = []

        async def ensure_public(self, url):
            self.calls.append(url)

    guard = AllowMockOrigin()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as transport:
        client = SafeHttpProbeClient(
            "offline-agent",
            timeout_seconds=1,
            max_redirects=2,
            max_probe_bytes=1024,
            guard=guard,
            client=transport,
        )
        with pytest.raises(httpx.TooManyRedirects):
            await client.get("https://example.com/loop")

    assert len(requests) == 3
    assert len(guard.calls) == 3
    assert all("authorization" not in request.headers for request in requests)
    assert all("cookie" not in request.headers for request in requests)


@pytest.mark.asyncio
async def test_one_hop_probe_preserves_response_bound_and_rejects_auth_headers():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, content=b"x" * 4096, request=request)

    class AllowMockOrigin:
        async def ensure_public(self, url):
            return None

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as transport:
        client = SafeHttpProbeClient(
            "offline-agent",
            timeout_seconds=1,
            max_redirects=2,
            max_probe_bytes=1024,
            guard=AllowMockOrigin(),
            client=transport,
        )
        response = await client.get_once("https://example.com/article")
        with pytest.raises(ValueError, match="Authenticated request headers"):
            await client.get_once(
                "https://example.com/article",
                headers={"Authorization": "Bearer forbidden"},
            )

    assert len(response.body) == 1024
    assert requests[0].headers["range"] == "bytes=0-1023"
