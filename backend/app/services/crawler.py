"""Bounded, rate-limited crawler that consumes qualification decisions.

爬虫只处理已通过同源、robots 和公开访问检查的 URL，任何不确定状态都失败关闭。
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import (
    Awaitable,
    Callable,
    Dict,
    Iterable,
    Mapping,
    Optional,
    Sequence,
    Tuple,
)
from urllib.parse import urljoin, urlsplit, urlunsplit

from app.models import SourceRecord
from app.schemas import AccessStatus, RetrievalMethod, RobotsStatus
from app.services.http_probe import (
    REDIRECT_STATUS_CODES,
    ProbeResponse,
    SafeHttpProbeClient,
)
from app.services.qualification import (
    QualificationReport,
    SourceQualificationEngine,
)


MAX_PAGE_BUDGET = 100


@dataclass(frozen=True)
class CrawlValidator:
    """Cached HTTP validators used to request only changed content."""

    etag: Optional[str] = None
    last_modified: Optional[str] = None

    def request_headers(self) -> Dict[str, str]:
        """Translate stored validators into standard conditional headers."""

        headers: Dict[str, str] = {}
        if self.etag:
            headers["If-None-Match"] = self.etag
        if self.last_modified:
            headers["If-Modified-Since"] = self.last_modified
        return headers


@dataclass(frozen=True)
class CrawlPageResult:
    """One bounded page attempt, including redirects, validators, and error state."""

    requested_url: str
    final_url: Optional[str]
    status_code: Optional[int]
    headers: Mapping[str, str]
    body: bytes
    redirects: Tuple[str, ...]
    not_modified: bool
    validator: CrawlValidator
    error: Optional[str] = None


@dataclass(frozen=True)
class SkippedCrawlTarget:
    """Target rejected before content handling, with an audit-friendly reason."""

    url: str
    reason: str


@dataclass(frozen=True)
class CrawlBatchResult:
    """Immutable summary of completed pages and policy-skipped targets."""

    pages: Tuple[CrawlPageResult, ...]
    skipped: Tuple[SkippedCrawlTarget, ...]
    budget_exhausted: bool


@dataclass(frozen=True)
class _QualificationTarget:
    """Minimal source-like object for independently qualifying an extra path."""

    url: str
    search_usable: bool
    content_extraction_possible: bool


class PerDomainRateLimiter:
    """Serialize starts per hostname while allowing unrelated hosts to proceed.

    每个域名有独立锁与计时器，所以不同站点可并行，同一站点不会突发请求。
    """

    def __init__(
        self,
        minimum_interval_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if minimum_interval_seconds < 0:
            raise ValueError("minimum_interval_seconds must be non-negative")
        self.minimum_interval_seconds = minimum_interval_seconds
        self._clock = clock
        self._sleeper = sleeper
        self._last_started: Dict[str, float] = {}
        self._domain_locks: Dict[str, asyncio.Lock] = {}
        self._domain_locks_guard = asyncio.Lock()

    async def wait_for_slot(self, url: str) -> None:
        """Wait until the URL's hostname may start its next request."""

        domain = _domain(url)
        async with self._domain_locks_guard:
            domain_lock = self._domain_locks.setdefault(domain, asyncio.Lock())

        async with domain_lock:
            now = self._clock()
            previous = self._last_started.get(domain)
            if previous is not None:
                delay = previous + self.minimum_interval_seconds - now
                if delay > 0:
                    await self._sleeper(delay)
            self._last_started[domain] = self._clock()


class RateLimitedProbeClient:
    """Probe-compatible decorator that rate-limits every redirect hop.

    限速是按每次 HTTP hop 而非按逻辑请求计算，因此重定向也不会绕过节流。
    """

    def __init__(
        self,
        client: SafeHttpProbeClient,
        limiter: PerDomainRateLimiter,
    ) -> None:
        self.client = client
        self.limiter = limiter

    @property
    def max_redirects(self) -> int:
        value = getattr(self.client, "max_redirects", 5)
        try:
            return max(0, int(value))
        except (TypeError, ValueError):
            return 5

    async def get(
        self, url: str, headers: Optional[Dict[str, str]] = None
    ) -> ProbeResponse:
        """Follow a bounded redirect chain while rate-limiting every hop."""

        current_url = url
        redirects = []
        for redirect_count in range(self.max_redirects + 1):
            response = await self.get_once(current_url, headers=headers)
            if response.status_code not in REDIRECT_STATUS_CODES:
                return ProbeResponse(
                    status_code=response.status_code,
                    final_url=response.final_url,
                    headers=response.headers,
                    body=response.body,
                    redirects=redirects,
                )
            location = _header(response.headers, "location")
            if not location:
                return ProbeResponse(
                    status_code=response.status_code,
                    final_url=response.final_url,
                    headers=response.headers,
                    body=b"",
                    redirects=redirects,
                )
            if redirect_count >= self.max_redirects:
                raise ValueError("Source exceeded the configured redirect limit")
            current_url = urljoin(response.final_url or current_url, location)
            redirects.append(current_url)
        raise RuntimeError("Redirect loop ended unexpectedly")

    async def get_once(
        self, url: str, headers: Optional[Dict[str, str]] = None
    ) -> ProbeResponse:
        """Wait for the host slot, then fetch exactly one hop when supported."""

        await self.limiter.wait_for_slot(url)
        get_once = getattr(self.client, "get_once", None)
        if callable(get_once):
            return await get_once(url, headers=headers)
        return await self.client.get(url, headers=headers)

    async def aclose(self) -> None:
        await self.client.aclose()


class CompliantCrawler:
    """Fail-closed, bounded crawler over the existing qualification/probe APIs.

    The default qualification engine shares the rate-limited probe wrapper, so
    robots, access checks, and content requests all respect the same domain
    schedule.  Each requested path is qualified independently; denied targets
    are never handed to the content probe and there is no retry or bypass path.
    """

    def __init__(
        self,
        probe_client: SafeHttpProbeClient,
        user_agent: str,
        *,
        max_pages: int,
        minimum_domain_interval_seconds: float,
        qualifier: Optional[SourceQualificationEngine] = None,
        rate_limiter: Optional[PerDomainRateLimiter] = None,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        if not 1 <= max_pages <= MAX_PAGE_BUDGET:
            raise ValueError("max_pages must be between 1 and %d" % MAX_PAGE_BUDGET)
        if not user_agent.strip():
            raise ValueError("user_agent must not be blank")

        self.max_pages = max_pages
        if isinstance(probe_client, RateLimitedProbeClient):
            if rate_limiter is not None and probe_client.limiter is not rate_limiter:
                raise ValueError(
                    "rate_limiter must match the limiter on a wrapped probe client"
                )
            self.rate_limiter = probe_client.limiter
            self.probe_client = probe_client
        else:
            self.rate_limiter = rate_limiter or PerDomainRateLimiter(
                minimum_domain_interval_seconds,
                clock=clock,
                sleeper=sleeper,
            )
            self.probe_client = RateLimitedProbeClient(
                probe_client, self.rate_limiter
            )
        self.qualifier = qualifier or SourceQualificationEngine(
            self.probe_client, user_agent
        )

    async def crawl(
        self,
        source: SourceRecord,
        urls: Optional[Sequence[str]] = None,
        validators: Optional[Mapping[str, CrawlValidator]] = None,
    ) -> CrawlBatchResult:
        """Qualify and retrieve a bounded set of same-origin public pages.

        每个候选路径都单独验证；返回结果会区分策略跳过、HTTP 失败和未修改响应。
        """

        source_url = _without_fragment(str(source.url))
        source_origin = _origin(source_url)
        raw_candidates: Iterable[str] = urls if urls is not None else (source_url,)
        targets = []
        skipped = []
        seen = set()
        budget_exhausted = False

        # 范围边界 / Scope boundary: normalize and deduplicate targets before any
        # request, then reject URLs outside the already-qualified source origin.
        for raw_url in raw_candidates:
            if len(targets) >= self.max_pages:
                budget_exhausted = True
                break
            try:
                target = _without_fragment(urljoin(source_url, str(raw_url)))
                target_key = _url_key(target)
            except (TypeError, ValueError):
                skipped.append(
                    SkippedCrawlTarget(str(raw_url), "invalid_public_http_url")
                )
                continue
            if target_key in seen:
                continue
            seen.add(target_key)
            try:
                target_origin = _origin(target)
            except ValueError:
                skipped.append(SkippedCrawlTarget(target, "invalid_public_http_url"))
                continue
            if target_origin != source_origin:
                skipped.append(
                    SkippedCrawlTarget(target, "outside_qualified_source_origin")
                )
                continue
            targets.append(target)

        supplied_validators = _normalise_validators(source_url, validators or {})
        pages = []
        for target in targets:
            # Conditional headers make repeated monitoring cost-efficient and
            # allow a compliant 304 path without downloading unchanged content.
            validator = supplied_validators.get(_url_key(target))
            if validator is None and _url_key(target) == _url_key(source_url):
                validator = CrawlValidator(
                    etag=getattr(source, "etag", None),
                    last_modified=getattr(source, "last_modified_header", None),
                )
            validator = validator or CrawlValidator()
            request_headers = validator.request_headers()

            qualification_target = (
                source
                if _url_key(target) == _url_key(source_url)
                else _QualificationTarget(
                    url=target,
                    search_usable=bool(getattr(source, "search_usable", False)),
                    content_extraction_possible=bool(
                        getattr(source, "content_extraction_possible", False)
                    ),
                )
            )
            # The default qualifier returns the response it already fetched
            # during preflight.  Reusing it avoids a second unverified request
            # between the compliance decision and content handling.
            qualified_retrieve = getattr(
                self.qualifier, "qualify_and_retrieve", None
            )
            try:
                if callable(qualified_retrieve):
                    retrieval = await qualified_retrieve(
                        qualification_target,
                        headers=request_headers or None,
                    )
                    report = retrieval.report
                    response = retrieval.response
                else:
                    report = await self.qualifier.qualify(qualification_target)
                    response = None
            except Exception:
                skipped.append(SkippedCrawlTarget(target, "qualification_failed"))
                continue
            if not _qualification_allows_crawl(report):
                skipped.append(
                    SkippedCrawlTarget(target, "qualification_denied_crawler")
                )
                continue

            if response is None:
                # Legacy/custom qualifiers can still be injected for deterministic
                # tests, but they only receive a one-hop fetch.  Redirects are not
                # followed because no parser-backed policy is available here.
                try:
                    response = await self.probe_client.get_once(
                        target, headers=request_headers or None
                    )
                except Exception as exc:
                    pages.append(
                        CrawlPageResult(
                            requested_url=target,
                            final_url=None,
                            status_code=None,
                            headers={},
                            body=b"",
                            redirects=(),
                            not_modified=False,
                            validator=validator,
                            error="request_failed:%s" % type(exc).__name__,
                        )
                    )
                    continue

            not_modified = response.status_code == 304
            try:
                final_url = _without_fragment(response.final_url or target)
            except ValueError:
                pages.append(
                    CrawlPageResult(
                        requested_url=target,
                        final_url=None,
                        status_code=response.status_code,
                        headers=dict(response.headers),
                        body=b"",
                        redirects=tuple(response.redirects),
                        not_modified=False,
                        validator=validator,
                        error="invalid_response_url",
                    )
                )
                continue
            response_within_origin = False
            try:
                response_within_origin = _origin(final_url) == source_origin
            except ValueError:
                pass

            response_etag = _header(response.headers, "etag")
            response_last_modified = _header(response.headers, "last-modified")
            if not_modified:
                response_etag = response_etag or validator.etag
                response_last_modified = (
                    response_last_modified or validator.last_modified
                )
            next_validator = CrawlValidator(
                etag=response_etag,
                last_modified=response_last_modified,
            )

            # Only a successful, same-origin, changed response may expose a body
            # to the document layer.  Error/redirect/304 bodies remain discarded.
            successful_content = 200 <= response.status_code < 300 and not not_modified
            error = None
            if not response_within_origin:
                error = "redirect_left_qualified_source_origin"
            elif response.status_code in REDIRECT_STATUS_CODES:
                error = "redirect_requires_compliant_qualification"
            elif not successful_content and not not_modified:
                error = "http_status_%d" % response.status_code

            pages.append(
                CrawlPageResult(
                    requested_url=target,
                    final_url=final_url,
                    status_code=response.status_code,
                    headers=dict(response.headers),
                    body=(
                        response.body
                        if successful_content and response_within_origin
                        else b""
                    ),
                    redirects=tuple(response.redirects),
                    not_modified=not_modified,
                    validator=next_validator,
                    error=error,
                )
            )

        return CrawlBatchResult(
            pages=tuple(pages),
            skipped=tuple(skipped),
            budget_exhausted=budget_exhausted,
        )

    async def aclose(self) -> None:
        await self.probe_client.aclose()


def _qualification_allows_crawl(report: QualificationReport) -> bool:
    """Reassert every crawler invariant instead of trusting the method alone."""

    return (
        report.decision.method == RetrievalMethod.crawler
        and report.robots_status in {RobotsStatus.allowed, RobotsStatus.not_found}
        and report.access_status == AccessStatus.public
        and report.content_extraction_possible
    )


def _normalise_validators(
    source_url: str, validators: Mapping[str, CrawlValidator]
) -> Dict[Tuple[str, str, int, str, str], CrawlValidator]:
    """Key caller-supplied validators by canonical same-origin URL components."""

    normalised = {}
    for raw_url, validator in validators.items():
        try:
            url = _without_fragment(urljoin(source_url, str(raw_url)))
            normalised[_url_key(url)] = validator
        except (TypeError, ValueError):
            continue
    return normalised


def _header(headers: Mapping[str, str], name: str) -> Optional[str]:
    wanted = name.casefold()
    for key, value in headers.items():
        if str(key).casefold() == wanted:
            return str(value)
    return None


def _without_fragment(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("URL must be an absolute public HTTP(S) URL")
    if parsed.username or parsed.password:
        raise ValueError("URL credentials are not allowed")
    # Accessing port validates malformed port strings before a request is made.
    parsed.port
    return urlunsplit(
        (parsed.scheme.lower(), parsed.netloc, parsed.path or "/", parsed.query, "")
    )


def _domain(url: str) -> str:
    parsed = urlsplit(url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("URL must be an absolute HTTP(S) URL")
    return parsed.hostname.encode("idna").decode("ascii").casefold()


def _origin(url: str) -> Tuple[str, str, int]:
    parsed = urlsplit(url)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        raise ValueError("URL must be an absolute HTTP(S) URL")
    if parsed.username or parsed.password:
        raise ValueError("URL credentials are not allowed")
    scheme = parsed.scheme.lower()
    port = parsed.port or (443 if scheme == "https" else 80)
    return scheme, _domain(url), port


def _url_key(url: str) -> Tuple[str, str, int, str, str]:
    scheme, domain, port = _origin(url)
    parsed = urlsplit(url)
    return scheme, domain, port, parsed.path or "/", parsed.query
