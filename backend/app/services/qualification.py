"""Fail-closed source qualification for robots, access, and public feeds.

该引擎先判定是否可合规直接访问，再交由策略层选择 crawler、search API 或 inactive。
"""

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import List, Mapping, Optional, Protocol, Set, Tuple
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import feedparser
import httpx
from bs4 import BeautifulSoup

from app.models import SourceRecord
from app.schemas import AccessStatus, Availability, RobotsStatus
from app.services.http_probe import REDIRECT_STATUS_CODES, ProbeResponse
from app.services.strategy import StrategyDecision, decide_retrieval_strategy


DEFAULT_QUALIFICATION_REDIRECT_LIMIT = 5
MAX_QUALIFICATION_REDIRECT_LIMIT = 10


class ProbeClient(Protocol):
    """Minimal bounded HTTP contract required by source qualification."""

    async def get(self, url: str, headers: Optional[dict] = None) -> ProbeResponse:
        ...

    async def aclose(self) -> None:
        ...


@dataclass
class RobotsCheck:
    """Parsed robots outcome plus parser and advertised sitemap URLs."""

    status: RobotsStatus
    checked_at: datetime
    parser: Optional[RobotFileParser]
    sitemaps: List[str]


@dataclass
class AccessCheck:
    """Public-access outcome and the already-fetched bounded response, if any."""

    status: AccessStatus
    checked_at: datetime
    response: Optional[ProbeResponse]
    extraction_possible: bool


@dataclass
class QualificationReport:
    """Complete auditable input and output of one source qualification."""

    robots_status: RobotsStatus
    robots_checked_at: datetime
    access_status: AccessStatus
    access_checked_at: datetime
    availability: Availability
    content_extraction_possible: bool
    decision: StrategyDecision
    checked_at: datetime


@dataclass
class QualifiedRetrieval:
    """Qualification report paired with its reusable content response."""

    report: QualificationReport
    response: Optional[ProbeResponse]


class RedirectComplianceError(ValueError):
    """A redirect could not be followed without weakening the crawl policy."""


class SourceQualificationEngine:
    """Evaluate one source without bypassing robots or access barriers.

    所有跳转逐跳验证同源性和 robots 规则，并且登录、CAPTCHA、订阅墙都会被当作受限访问。
    """

    def __init__(self, probe_client: ProbeClient, user_agent: str) -> None:
        self.probe_client = probe_client
        self.user_agent = user_agent

    async def qualify(self, source: SourceRecord) -> QualificationReport:
        """Run the full qualification, including bounded structured discovery."""

        retrieval = await self._evaluate(
            source,
            access_headers=None,
            check_structured_availability=True,
        )
        return retrieval.report

    async def qualify_and_retrieve(
        self, source: SourceRecord, headers: Optional[dict] = None
    ) -> QualifiedRetrieval:
        """Qualify and fetch once through the same redirect-safe policy path.

        This is the crawler boundary.  It avoids a second content request after
        qualification and gives the caller the already bounded response.

        这是爬虫边界：复用预检响应，消除“验证后又发起未验证请求”的窗口。
        """

        return await self._evaluate(
            source,
            access_headers=headers,
            check_structured_availability=False,
        )

    async def _evaluate(
        self,
        source: SourceRecord,
        access_headers: Optional[dict],
        check_structured_availability: bool,
    ) -> QualifiedRetrieval:
        checked_at = datetime.now(timezone.utc)
        robots = await self._check_robots(source.url, checked_at)

        # 失败关闭 / Fail closed: blocked or unparseable robots policy stops the
        # workflow before source content is requested.  Search API remains the
        # deterministic fallback when its discovery result is usable.
        if robots.status in {RobotsStatus.allowed, RobotsStatus.not_found}:
            access = await self._check_access(
                source.url,
                checked_at,
                robots=robots,
                headers=access_headers,
                previous_extraction_possible=bool(
                    getattr(source, "content_extraction_possible", False)
                ),
            )
        else:
            access = AccessCheck(
                status=(
                    AccessStatus.restricted
                    if robots.status == RobotsStatus.blocked
                    else AccessStatus.unavailable
                ),
                checked_at=checked_at,
                response=None,
                extraction_possible=False,
            )

        availability = Availability()
        if (
            check_structured_availability
            and access.status == AccessStatus.public
            and access.response is not None
            and robots.status not in {RobotsStatus.blocked, RobotsStatus.unknown}
        ):
            availability = await self._check_structured_availability(
                source.url, access.response, robots
            )

        decision = decide_retrieval_strategy(
            robots_status=robots.status,
            access_status=access.status,
            content_extraction_possible=access.extraction_possible,
            search_usable=source.search_usable,
        )
        report = QualificationReport(
            robots_status=robots.status,
            robots_checked_at=robots.checked_at,
            access_status=access.status,
            access_checked_at=access.checked_at,
            availability=availability,
            content_extraction_possible=access.extraction_possible,
            decision=decision,
            checked_at=checked_at,
        )
        return QualifiedRetrieval(report=report, response=access.response)

    async def _check_robots(self, source_url: str, checked_at: datetime) -> RobotsCheck:
        """Fetch and conservatively parse the source-origin robots policy."""

        parts = urlsplit(source_url)
        robots_url = "%s://%s/robots.txt" % (parts.scheme, parts.netloc)
        try:
            response = await self._get_with_compliant_redirects(
                robots_url,
                allowed_origin_url=source_url,
                robots=None,
                headers={"Accept": "text/plain,*/*;q=0.1"},
            )
        except (httpx.HTTPError, OSError, ValueError, RedirectComplianceError):
            return RobotsCheck(RobotsStatus.unknown, checked_at, None, [])

        if response.status_code in {404, 410}:
            return RobotsCheck(RobotsStatus.not_found, checked_at, None, [])
        if response.status_code in {401, 403}:
            return RobotsCheck(RobotsStatus.blocked, checked_at, None, [])
        if not 200 <= response.status_code < 300:
            return RobotsCheck(RobotsStatus.unknown, checked_at, None, [])

        lines = response.body.decode("utf-8", errors="replace").splitlines()
        if not self._robots_document_is_valid(lines):
            return RobotsCheck(RobotsStatus.unknown, checked_at, None, [])

        parser = RobotFileParser()
        parser.set_url(response.final_url)
        try:
            parser.parse(lines)
            status = (
                RobotsStatus.allowed
                if parser.can_fetch(self.user_agent, source_url)
                else RobotsStatus.blocked
            )
        except (TypeError, ValueError):
            return RobotsCheck(RobotsStatus.unknown, checked_at, None, [])
        sitemaps = parser.site_maps() or []
        return RobotsCheck(status, checked_at, parser, sitemaps)

    async def _check_access(
        self,
        source_url: str,
        checked_at: datetime,
        robots: Optional[RobotsCheck] = None,
        headers: Optional[dict] = None,
        previous_extraction_possible: bool = False,
    ) -> AccessCheck:
        """Classify direct access and retain the response for safe reuse."""

        if robots is not None and robots.status not in {
            RobotsStatus.allowed,
            RobotsStatus.not_found,
        }:
            return AccessCheck(AccessStatus.restricted, checked_at, None, False)
        try:
            response = await self._get_with_compliant_redirects(
                source_url,
                allowed_origin_url=source_url,
                robots=robots,
                headers=headers,
            )
        except RedirectComplianceError:
            return AccessCheck(AccessStatus.restricted, checked_at, None, False)
        except (httpx.HTTPError, OSError, ValueError):
            return AccessCheck(AccessStatus.unavailable, checked_at, None, False)

        # 304 contains no new body.  Preserve the previous extraction capability
        # rather than incorrectly marking a cached public source as empty.
        if response.status_code == 304:
            return AccessCheck(
                AccessStatus.public,
                checked_at,
                response,
                previous_extraction_possible,
            )
        if 200 <= response.status_code < 300:
            if self._is_restriction_interstitial(response):
                return AccessCheck(
                    AccessStatus.restricted, checked_at, response, False
                )
            return AccessCheck(
                AccessStatus.public,
                checked_at,
                response,
                self._content_is_extractable(response),
            )
        if response.status_code in {401, 403, 407, 429}:
            return AccessCheck(AccessStatus.restricted, checked_at, response, False)
        return AccessCheck(AccessStatus.unavailable, checked_at, response, False)

    async def _get_with_compliant_redirects(
        self,
        url: str,
        *,
        allowed_origin_url: str,
        robots: Optional[RobotsCheck],
        headers: Optional[dict] = None,
    ) -> ProbeResponse:
        """Fetch redirects one hop at a time, checking policy before each hop.

        目标在交给 HTTP 客户端前就必须通过同源与 robots 检查。
        """

        current_url = url
        redirects: List[str] = []
        redirect_limit = self._redirect_limit()
        for redirect_count in range(redirect_limit + 1):
            # 跳转逐跳验证 / Per-hop verification happens before HTTP receives
            # the URL, so a disallowed redirect target is never downloaded first.
            self._ensure_redirect_target_allowed(
                current_url, allowed_origin_url, robots
            )
            response = await self._get_once(current_url, headers=headers)

            # A compliant one-hop client cannot already have followed redirects.
            if response.redirects:
                raise RedirectComplianceError(
                    "Probe client followed a redirect before policy verification"
                )
            self._ensure_redirect_target_allowed(
                response.final_url or current_url, allowed_origin_url, robots
            )

            if response.status_code not in REDIRECT_STATUS_CODES:
                return ProbeResponse(
                    status_code=response.status_code,
                    final_url=response.final_url,
                    headers=response.headers,
                    body=response.body,
                    redirects=redirects,
                )

            location = self._header(response.headers, "location")
            if not location:
                return ProbeResponse(
                    status_code=response.status_code,
                    final_url=response.final_url,
                    headers=response.headers,
                    body=b"",
                    redirects=redirects,
                )
            if redirect_count >= redirect_limit:
                raise httpx.TooManyRedirects(
                    "Source exceeded the qualification redirect limit",
                    request=httpx.Request("GET", current_url),
                )

            target_url = urljoin(response.final_url or current_url, location)
            # This check happens before the next loop can hand the target to HTTP.
            self._ensure_redirect_target_allowed(
                target_url, allowed_origin_url, robots
            )
            redirects.append(target_url)
            current_url = target_url

        raise RuntimeError("Redirect loop ended unexpectedly")

    async def _get_once(
        self, url: str, headers: Optional[dict] = None
    ) -> ProbeResponse:
        get_once = getattr(self.probe_client, "get_once", None)
        if callable(get_once):
            return await get_once(url, headers=headers)
        return await self.probe_client.get(url, headers=headers)

    def _redirect_limit(self) -> int:
        configured = getattr(self.probe_client, "max_redirects", None)
        if configured is None:
            wrapped = getattr(self.probe_client, "client", None)
            configured = getattr(wrapped, "max_redirects", None)
        if configured is None:
            configured = DEFAULT_QUALIFICATION_REDIRECT_LIMIT
        try:
            value = int(configured)
        except (TypeError, ValueError):
            value = DEFAULT_QUALIFICATION_REDIRECT_LIMIT
        return min(MAX_QUALIFICATION_REDIRECT_LIMIT, max(0, value))

    def _ensure_redirect_target_allowed(
        self,
        target_url: str,
        allowed_origin_url: str,
        robots: Optional[RobotsCheck],
    ) -> None:
        if not self._same_origin(allowed_origin_url, target_url):
            raise RedirectComplianceError(
                "Redirect target left the qualified source origin"
            )
        if robots is None:
            return
        if robots.status == RobotsStatus.not_found:
            return
        if robots.status != RobotsStatus.allowed or robots.parser is None:
            raise RedirectComplianceError("Robots policy is not verifiably permissive")
        if not robots.parser.can_fetch(self.user_agent, target_url):
            raise RedirectComplianceError("Redirect target is blocked by robots.txt")

    def _content_is_extractable(self, response: ProbeResponse) -> bool:
        """Accept populated feeds or sufficiently substantive public text."""

        content_type = (self._header(response.headers, "content-type") or "").lower()
        if any(
            feed_type in content_type
            for feed_type in ("application/rss+xml", "application/atom+xml")
        ):
            return bool(feedparser.parse(response.body).entries)
        if "xml" in content_type:
            parsed = feedparser.parse(response.body)
            return bool(parsed.entries)
        if "html" not in content_type and "text/plain" not in content_type:
            return False

        soup = BeautifulSoup(response.body, "html.parser")
        for tag in soup(["script", "style", "noscript", "template"]):
            tag.decompose()
        text = " ".join(soup.get_text(" ", strip=True).split())
        return len(text) >= 120

    def _is_restriction_interstitial(self, response: ProbeResponse) -> bool:
        """Recognize strong access barriers without guessing from one keyword.

        Structural markers and explicit phrases reduce false positives for a
        normal article that merely discusses login, CAPTCHA, or subscriptions.
        """

        content_type = self._header(response.headers, "content-type") or ""
        if "html" not in content_type.lower() and "text" not in content_type.lower():
            return False

        decoded = response.body.decode("utf-8", errors="replace")
        lowered = " ".join(decoded.casefold().split())
        strong_phrases = (
            "sign in to continue",
            "log in to continue",
            "authentication required",
            "verify you are human",
            "complete the security check",
            "subscribe to continue reading",
            "subscription required to continue",
            "this content is for subscribers only",
        )
        if any(phrase in lowered for phrase in strong_phrases):
            return True

        soup = BeautifulSoup(response.body, "html.parser")
        password_input = soup.find(
            "input", attrs={"type": re.compile(r"^password$", re.I)}
        )
        path = urlsplit(response.final_url).path.casefold()
        if password_input and any(
            segment in path for segment in ("/login", "/sign-in", "/signin", "/auth")
        ):
            return True
        password_form = password_input.find_parent("form") if password_input else None
        form_action = (
            str(password_form.get("action") or "").casefold()
            if password_form
            else ""
        )
        if password_input and any(
            segment in form_action
            for segment in ("login", "sign-in", "signin", "authenticate")
        ):
            return True
        if (
            password_input
            and not soup.find("article")
            and ("forgot password" in lowered or "create account" in lowered)
        ):
            return True

        structural_markers = (
            "g-recaptcha",
            "h-captcha",
            "hcaptcha",
            "cf-chl-",
            "challenge-platform",
            "subscription-wall",
            "paywall-overlay",
        )
        if any(marker in decoded.casefold() for marker in structural_markers):
            return True
        if "checking your browser" in lowered and "enable javascript" in lowered:
            return True
        if "already a subscriber" in lowered and (
            "sign in" in lowered or "log in" in lowered
        ):
            return True
        return False

    @staticmethod
    def _robots_document_is_valid(lines: List[str]) -> bool:
        """Reject directive-free or structurally incomplete robots documents."""

        saw_user_agent = False
        group_open = False
        group_has_rule = False
        for raw_line in lines:
            line = raw_line.lstrip("\ufeff").split("#", 1)[0].strip()
            if not line:
                continue
            if "\x00" in line or ":" not in line:
                return False
            directive, value = line.split(":", 1)
            directive = directive.strip().casefold()
            value = value.strip()
            if not re.fullmatch(r"[a-z][a-z-]*", directive):
                return False
            if directive == "user-agent":
                if not value:
                    return False
                if group_open and group_has_rule:
                    group_has_rule = False
                group_open = True
                saw_user_agent = True
            elif directive in {"allow", "disallow"}:
                if not group_open:
                    return False
                group_has_rule = True

        return saw_user_agent and group_open and group_has_rule

    async def _check_structured_availability(
        self,
        source_url: str,
        source_response: ProbeResponse,
        robots: RobotsCheck,
    ) -> Availability:
        """Probe a small same-origin set for RSS, sitemap, and API endpoints.

        候选数量受限，且每个结构化端点仍需通过 robots 与重定向策略。
        """

        rss_candidates, api_candidates = self._discover_html_links(
            source_url, source_response
        )
        origin = self._origin(source_url)
        if not rss_candidates:
            rss_candidates.update({urljoin(origin, "/feed"), urljoin(origin, "/rss.xml")})

        sitemap_candidates: Set[str] = set(robots.sitemaps)
        sitemap_candidates.add(urljoin(origin, "/sitemap.xml"))

        rss = await self._first_valid(
            source_url,
            sorted(rss_candidates),
            robots,
            self._is_feed_response,
            limit=3,
        )
        sitemap = await self._first_valid(
            source_url,
            sorted(sitemap_candidates),
            robots,
            self._is_sitemap_response,
            limit=3,
        )
        api = await self._first_valid(
            source_url,
            sorted(api_candidates),
            robots,
            self._is_api_response,
            limit=2,
        )
        return Availability(rss=rss, sitemap=sitemap, api=api)

    def _discover_html_links(
        self, source_url: str, response: ProbeResponse
    ) -> Tuple[Set[str], Set[str]]:
        content_type = response.headers.get("content-type", "").lower()
        if "html" not in content_type:
            return set(), set()

        rss: Set[str] = set()
        api: Set[str] = set()
        soup = BeautifulSoup(response.body, "html.parser")
        for tag in soup.find_all(["link", "a"], href=True):
            candidate = urljoin(response.final_url or source_url, str(tag.get("href")))
            if not self._same_origin(source_url, candidate):
                continue
            media_type = str(tag.get("type") or "").lower()
            rel_values = {str(value).lower() for value in (tag.get("rel") or [])}
            path = urlsplit(candidate).path.lower()
            if (
                media_type in {"application/rss+xml", "application/atom+xml"}
                or path.endswith((".rss", "/feed", "/rss.xml", "/atom.xml"))
            ):
                rss.add(candidate)
            if (
                "service" in rel_values
                or path.endswith(("openapi.json", "openapi.yaml", "swagger.json"))
            ):
                api.add(candidate)
        return rss, api

    async def _first_valid(
        self,
        source_url: str,
        candidates: List[str],
        robots: RobotsCheck,
        validator,
        limit: int,
    ) -> bool:
        checked = 0
        for candidate in candidates:
            if checked >= limit:
                break
            if not candidate.startswith(("http://", "https://")):
                continue
            if not self._same_origin(source_url, candidate):
                continue
            checked += 1
            try:
                response = await self._get_with_compliant_redirects(
                    candidate,
                    allowed_origin_url=source_url,
                    robots=robots,
                )
            except (httpx.HTTPError, OSError, ValueError, RedirectComplianceError):
                continue
            if 200 <= response.status_code < 300 and validator(response):
                return True
        return False

    @staticmethod
    def _is_feed_response(response: ProbeResponse) -> bool:
        parsed = feedparser.parse(response.body)
        return bool(parsed.entries) and not bool(getattr(parsed, "bozo", False))

    @staticmethod
    def _is_sitemap_response(response: ProbeResponse) -> bool:
        content_type = response.headers.get("content-type", "").lower()
        body_start = response.body[:500].lower()
        return (
            "xml" in content_type
            and (b"<urlset" in body_start or b"<sitemapindex" in body_start)
        )

    @staticmethod
    def _is_api_response(response: ProbeResponse) -> bool:
        content_type = response.headers.get("content-type", "").lower()
        return "json" in content_type or "yaml" in content_type

    @staticmethod
    def _origin(url: str) -> str:
        parts = urlsplit(url)
        return "%s://%s" % (parts.scheme, parts.netloc)

    @classmethod
    def _same_origin(cls, left: str, right: str) -> bool:
        try:
            return cls._origin_key(left) == cls._origin_key(right)
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _origin_key(url: str) -> Tuple[str, str, int]:
        parts = urlsplit(url)
        scheme = parts.scheme.casefold()
        if scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError("URL must be absolute HTTP(S)")
        if parts.username or parts.password:
            raise ValueError("URL credentials are not allowed")
        port = parts.port or (443 if scheme == "https" else 80)
        host = parts.hostname.encode("idna").decode("ascii").casefold()
        return scheme, host, port

    @staticmethod
    def _header(headers: Mapping[str, str], name: str) -> Optional[str]:
        wanted = name.casefold()
        for key, value in headers.items():
            if str(key).casefold() == wanted:
                return str(value)
        return None
