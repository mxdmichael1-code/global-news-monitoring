"""Unit tests for robots, accessibility, and deterministic retrieval routing."""

from typing import Dict, Optional

import pytest

from app.models import SourceRecord
from app.schemas import AccessStatus, RetrievalMethod, RobotsStatus
from app.services.http_probe import ProbeResponse
from app.services.qualification import SourceQualificationEngine
from app.services.strategy import decide_retrieval_strategy


def response(url: str, status: int, body: bytes = b"", content_type: str = "text/plain"):
    return ProbeResponse(
        status_code=status,
        final_url=url,
        headers={"content-type": content_type},
        body=body,
        redirects=[],
    )


class FakeProbe:
    def __init__(self, routes: Dict[str, ProbeResponse]) -> None:
        self.routes = routes
        self.calls = []

    async def get(self, url: str, headers: Optional[dict] = None) -> ProbeResponse:
        self.calls.append(url)
        return self.routes.get(url, response(url, 404))

    async def aclose(self) -> None:
        return None


def source(search_usable: bool = True) -> SourceRecord:
    return SourceRecord(
        name="Example Ministry",
        domain="example.com",
        url="https://example.com/news",
        normalized_url="https://example.com/news",
        search_usable=search_usable,
    )


@pytest.mark.asyncio
async def test_qualification_selects_crawler_for_public_extractable_source():
    html = (
        b'<html><head><link rel="alternate" type="application/rss+xml" '
        b'href="/feed"></head><body><article>'
        + (b"Public government policy announcement and supporting context. " * 5)
        + b"</article></body></html>"
    )
    feed = b"""<?xml version='1.0'?><rss version='2.0'><channel><title>Updates</title>
    <item><title>Policy update</title><link>https://example.com/news/1</link></item>
    </channel></rss>"""
    sitemap = b"<?xml version='1.0'?><urlset><url><loc>https://example.com/news</loc></url></urlset>"
    probe = FakeProbe(
        {
            "https://example.com/robots.txt": response(
                "https://example.com/robots.txt",
                200,
                b"User-agent: *\nAllow: /\nSitemap: https://example.com/sitemap.xml",
            ),
            "https://example.com/news": response(
                "https://example.com/news", 200, html, "text/html"
            ),
            "https://example.com/feed": response(
                "https://example.com/feed", 200, feed, "application/rss+xml"
            ),
            "https://example.com/sitemap.xml": response(
                "https://example.com/sitemap.xml", 200, sitemap, "application/xml"
            ),
        }
    )
    report = await SourceQualificationEngine(probe, "GlobalSourceRegistry/0.1").qualify(
        source()
    )

    assert report.robots_status == RobotsStatus.allowed
    assert report.access_status == AccessStatus.public
    assert report.availability.rss is True
    assert report.availability.sitemap is True
    assert report.decision.method == RetrievalMethod.crawler


@pytest.mark.asyncio
async def test_blocked_robots_uses_search_api_without_structured_probing():
    html = b"<html><body>" + (b"Public text " * 30) + b"</body></html>"
    probe = FakeProbe(
        {
            "https://example.com/robots.txt": response(
                "https://example.com/robots.txt", 200, b"User-agent: *\nDisallow: /"
            ),
            "https://example.com/news": response(
                "https://example.com/news", 200, html, "text/html"
            ),
        }
    )
    report = await SourceQualificationEngine(probe, "GlobalSourceRegistry/0.1").qualify(
        source()
    )

    assert report.robots_status == RobotsStatus.blocked
    assert report.decision.method == RetrievalMethod.search_api
    # A blocked robots policy fails closed before any source-content request.
    assert probe.calls == ["https://example.com/robots.txt"]


def test_deterministic_strategy_never_crawls_unknown_robots():
    decision = decide_retrieval_strategy(
        robots_status=RobotsStatus.unknown,
        access_status=AccessStatus.public,
        content_extraction_possible=True,
        search_usable=True,
    )
    assert decision.method == RetrievalMethod.search_api

    inactive = decide_retrieval_strategy(
        robots_status=RobotsStatus.blocked,
        access_status=AccessStatus.restricted,
        content_extraction_possible=False,
        search_usable=False,
    )
    assert inactive.method == RetrievalMethod.inactive
