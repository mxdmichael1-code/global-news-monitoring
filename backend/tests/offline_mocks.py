"""Reusable, deterministic fakes for the offline compliance suite."""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, Iterable, List, Mapping, Optional, Sequence

from app.schemas import (
    AccessStatus,
    Availability,
    RetrievalMethod,
    RobotsStatus,
    SearchResult,
    SourceStatus,
)
from app.search.providers import SearchProvider
from app.services.crawler import CrawlBatchResult
from app.services.http_probe import ProbeResponse
from app.services.qualification import QualificationReport
from app.services.strategy import StrategyDecision


def mock_response(
    url: str,
    status_code: int = 200,
    *,
    headers: Optional[Mapping[str, str]] = None,
    body: bytes = b"",
    final_url: Optional[str] = None,
    redirects: Optional[Sequence[str]] = None,
) -> ProbeResponse:
    return ProbeResponse(
        status_code=status_code,
        final_url=final_url or url,
        headers=dict(headers or {"content-type": "text/plain"}),
        body=body,
        redirects=list(redirects or []),
    )


@dataclass(frozen=True)
class MockWebsite:
    domain: str
    robots_txt: Optional[str]
    status_code: int
    headers: Optional[Mapping[str, str]] = None
    content: str = ""
    path: str = "/news/update"

    @property
    def origin(self) -> str:
        return "https://%s" % self.domain

    @property
    def url(self) -> str:
        return "%s%s" % (self.origin, self.path)

    def routes(self) -> Dict[str, ProbeResponse]:
        robots_url = "%s/robots.txt" % self.origin
        if self.robots_txt is None:
            robots = mock_response(robots_url, 404)
        else:
            robots = mock_response(
                robots_url,
                200,
                headers={"content-type": "text/plain"},
                body=self.robots_txt.encode("utf-8"),
            )
        return {
            robots_url: robots,
            self.url: mock_response(
                self.url,
                self.status_code,
                headers=self.headers or {"content-type": "text/html"},
                body=self.content.encode("utf-8"),
            ),
        }


class MockProbe:
    def __init__(
        self,
        routes: Optional[Mapping[str, ProbeResponse]] = None,
        default_status: int = 404,
        max_redirects: int = 5,
    ) -> None:
        self.routes = dict(routes or {})
        self.default_status = default_status
        self.max_redirects = max_redirects
        self.calls: List[dict] = []
        self.closed = False

    async def get(self, url: str, headers: Optional[dict] = None) -> ProbeResponse:
        self.calls.append({"url": url, "headers": dict(headers or {})})
        return self.routes.get(url, mock_response(url, self.default_status))

    async def get_once(
        self, url: str, headers: Optional[dict] = None
    ) -> ProbeResponse:
        return await self.get(url, headers=headers)

    async def aclose(self) -> None:
        self.closed = True


class ForbiddenProbe(MockProbe):
    async def get(self, url: str, headers: Optional[dict] = None) -> ProbeResponse:
        self.calls.append({"url": url, "headers": dict(headers or {})})
        raise AssertionError("This mode must not probe or crawl a source website")


class CountingSearchProvider(SearchProvider):
    def __init__(self, name: str, results: Iterable[SearchResult]) -> None:
        self.name = name
        self.results = list(results)
        self.calls: List[dict] = []

    async def search(
        self,
        query: str,
        region: Optional[str] = None,
        industry: Optional[str] = None,
    ) -> List[SearchResult]:
        self.calls.append(
            {"query": query, "region": region, "industry": industry}
        )
        return [item.model_copy(update={"provider": self.name}) for item in self.results]


class ForbiddenCrawler:
    def __init__(self) -> None:
        self.calls = []

    async def crawl(self, source, urls=None, validators=None):
        self.calls.append(source.url)
        raise AssertionError("Crawler must not be invoked in this scenario")

    async def aclose(self) -> None:
        return None


class SequenceCrawler:
    def __init__(self, batches: Sequence[CrawlBatchResult]) -> None:
        self.batches = list(batches)
        self.calls = []

    async def crawl(self, source, urls=None, validators=None) -> CrawlBatchResult:
        self.calls.append(source.url)
        if not self.batches:
            raise AssertionError("No mocked crawl result remains")
        return self.batches.pop(0)

    async def aclose(self) -> None:
        return None


@dataclass
class FakeSource:
    url: str
    search_usable: bool = True
    etag: Optional[str] = None
    last_modified_header: Optional[str] = None
    content_extraction_possible: bool = True


class FakeClock:
    def __init__(self) -> None:
        self.value = 0.0
        self.sleeps: List[float] = []

    def __call__(self) -> float:
        return self.value

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.value += seconds


def qualification_report(
    *,
    robots_status: RobotsStatus = RobotsStatus.allowed,
    access_status: AccessStatus = AccessStatus.public,
    extraction_possible: bool = True,
    method: RetrievalMethod = RetrievalMethod.crawler,
    search_usable: bool = True,
) -> QualificationReport:
    now = datetime.now(timezone.utc)
    if method == RetrievalMethod.inactive:
        source_status = SourceStatus.inactive
    else:
        source_status = SourceStatus.verified
    return QualificationReport(
        robots_status=robots_status,
        robots_checked_at=now,
        access_status=access_status,
        access_checked_at=now,
        availability=Availability(),
        content_extraction_possible=extraction_possible,
        decision=StrategyDecision(
            method=method,
            status=source_status,
            reason="offline mock qualification",
        ),
        checked_at=now,
    )


class StaticQualifier:
    def __init__(self, report: QualificationReport) -> None:
        self.report = report
        self.calls: List[str] = []

    async def qualify(self, source) -> QualificationReport:
        self.calls.append(str(source.url))
        return self.report


class PathAwareQualifier:
    def __init__(self) -> None:
        self.calls: List[str] = []

    async def qualify(self, source) -> QualificationReport:
        url = str(source.url)
        self.calls.append(url)
        if "/private/" in url:
            return qualification_report(
                robots_status=RobotsStatus.blocked,
                extraction_possible=False,
                method=RetrievalMethod.search_api,
            )
        return qualification_report()
