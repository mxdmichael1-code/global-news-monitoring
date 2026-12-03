"""Source-registry persistence, URL deduplication, and retrieval history.

来源记录是搜索发现、合规判定、文档与后续事件之间的稳定连接点。
"""

from datetime import datetime, timedelta, timezone
from typing import List, Optional, Sequence, Tuple
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SourceHistory, SourceRecord
from app.schemas import (
    DocumentRetrievalMethod,
    RetrievalMethod,
    SearchResult,
    SourceClassification,
    SourceCreate,
    SourceStatus,
)
from app.services.qualification import QualificationReport
from app.services.source_intelligence import infer_business_topics, infer_public_source_profile


TRACKING_QUERY_KEYS = {
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "ref",
    "source",
}


class SourceNotFound(LookupError):
    """Raised when a source ID cannot be resolved in the registry."""

    pass


def normalize_source_url(url: str) -> str:
    """Canonicalize a URL for deduplication without changing its content path.

    规范化会移除默认端口、片段和常见跟踪参数，但保留具有语义的查询参数。
    """

    parsed = urlsplit(url)
    host = (parsed.hostname or "").encode("idna").decode("ascii").lower()
    port = parsed.port
    default_port = (parsed.scheme.lower() == "https" and port == 443) or (
        parsed.scheme.lower() == "http" and port == 80
    )
    netloc = host if not port or default_port else "%s:%d" % (host, port)
    path = parsed.path or "/"
    if path != "/":
        path = path.rstrip("/") or "/"
    query_pairs = []
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        lower_key = key.lower()
        if lower_key.startswith("utm_") or lower_key in TRACKING_QUERY_KEYS:
            continue
        query_pairs.append((key, value))
    query = urlencode(sorted(query_pairs))
    return urlunsplit((parsed.scheme.lower(), netloc, path, query, ""))


class SourceRepository:
    """Transactional persistence API for sources and their routing state."""

    def __init__(self, session: AsyncSession, default_check_frequency_minutes: int) -> None:
        self.session = session
        self.default_check_frequency_minutes = default_check_frequency_minutes

    async def ingest_search_results(
        self,
        results: Sequence[SearchResult],
        region: Optional[str] = None,
        industry: Optional[str] = None,
        country: Optional[str] = None,
        continent: Optional[str] = None,
    ) -> List[SourceRecord]:
        """Deduplicate discovery results and merge them into source records.

        同一批和数据库中已有的 URL 都会合并，并保留更高的发现置信度。
        """

        sources: List[SourceRecord] = []
        self.last_new_sources_count = 0
        seen = set()
        for result in results:
            url = str(result.url)
            normalized = normalize_source_url(url)
            if normalized in seen:
                continue
            seen.add(normalized)
            existing = await self.session.scalar(
                select(SourceRecord).where(SourceRecord.normalized_url == normalized)
            )
            profile = infer_public_source_profile(
                result.source_name or result.title, url
            )
            topics = infer_business_topics(result.title, result.snippet, url)
            if industry:
                topics = [industry, *topics]
            if existing:
                existing.search_usable = True
                existing.discovery_provider = result.provider
                existing.language = result.language or existing.language
                existing.country = country or existing.country
                existing.continent = continent or region or existing.continent
                if existing.source_type == "unknown" and profile.source_type != "unknown":
                    existing.source_type = profile.source_type
                    existing.reliability_score = profile.reliability_score
                if result.confidence is not None:
                    existing.source_confidence = max(
                        existing.source_confidence or 0, result.confidence
                    )
                existing.industry_focus = list(dict.fromkeys([
                    *existing.industry_focus, *topics,
                ]))[:8]
                sources.append(existing)
                continue

            parts = urlsplit(normalized)
            source_name = (result.source_name or parts.hostname or result.title)[:300]
            source = SourceRecord(
                name=source_name,
                domain=parts.hostname or "",
                url=url,
                normalized_url=normalized,
                country=country,
                continent=continent or region,
                language=result.language,
                discovery_method="search_api",
                discovery_provider=result.provider,
                source_confidence=result.confidence,
                source_type=profile.source_type,
                reliability_score=profile.reliability_score,
                search_usable=True,
                industry_focus=list(dict.fromkeys(topics))[:8],
                check_frequency_minutes=self.default_check_frequency_minutes,
            )
            self.session.add(source)
            self.last_new_sources_count += 1
            sources.append(source)

        await self.session.commit()
        for source in sources:
            await self.session.refresh(source)
        return sources

    async def create_source(self, payload: SourceCreate) -> SourceRecord:
        normalized = normalize_source_url(str(payload.url))
        existing = await self.session.scalar(
            select(SourceRecord).where(SourceRecord.normalized_url == normalized)
        )
        if existing:
            return existing
        parts = urlsplit(normalized)
        source = SourceRecord(
            name=payload.name,
            domain=parts.hostname or "",
            url=str(payload.url),
            normalized_url=normalized,
            country=payload.country,
            continent=payload.continent,
            language=payload.language,
            source_type=payload.source_type.value,
            discovery_method="search_api",
            discovery_provider=payload.discovery_provider,
            source_confidence=payload.source_confidence,
            search_usable=payload.search_usable,
            check_frequency_minutes=payload.check_frequency_minutes,
        )
        self.session.add(source)
        await self.session.commit()
        await self.session.refresh(source)
        return source

    async def get(self, source_id: str) -> SourceRecord:
        source = await self.session.get(SourceRecord, source_id)
        if source is None:
            raise SourceNotFound("Source '%s' was not found" % source_id)
        return source

    async def list_sources(
        self,
        retrieval_method: Optional[RetrievalMethod] = None,
        status: Optional[SourceStatus] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[SourceRecord]:
        statement: Select[Tuple[SourceRecord]] = select(SourceRecord)
        if retrieval_method:
            statement = statement.where(
                SourceRecord.retrieval_method == retrieval_method.value
            )
        if status:
            statement = statement.where(SourceRecord.status == status.value)
        statement = statement.order_by(SourceRecord.updated_at.desc()).offset(offset).limit(limit)
        return list((await self.session.scalars(statement)).all())

    async def list_due(self, now: datetime, limit: int) -> List[SourceRecord]:
        statement = (
            select(SourceRecord)
            .where(
                (SourceRecord.next_check_at.is_(None))
                | (SourceRecord.next_check_at <= now)
            )
            .order_by(SourceRecord.next_check_at.asc().nullsfirst())
            .limit(limit)
        )
        return list((await self.session.scalars(statement)).all())

    async def apply_qualification(
        self, source: SourceRecord, report: QualificationReport
    ) -> bool:
        """Persist a report and append history only when the method changes.

        方法变更历史与当前状态在同一事务中提交，便于审计。
        """

        previous_method = source.retrieval_method
        source.robots_status = report.robots_status.value
        source.robots_checked_at = report.robots_checked_at
        source.access_status = report.access_status.value
        source.access_checked_at = report.access_checked_at
        source.availability = report.availability.model_dump()
        source.content_extraction_possible = report.content_extraction_possible
        source.retrieval_method = report.decision.method.value
        source.status = report.decision.status.value
        if report.decision.method == RetrievalMethod.crawler:
            source.preferred_retrieval = "crawler"
            source.current_retrieval = "crawler"
        elif report.decision.method == RetrievalMethod.search_api:
            if source.preferred_retrieval != "crawler":
                source.preferred_retrieval = "api"
            source.current_retrieval = "api_search"
        else:
            source.current_retrieval = "inactive"
        source.qualification_reason = report.decision.reason
        source.last_checked = report.checked_at
        source.next_check_at = report.checked_at + timedelta(
            minutes=source.check_frequency_minutes
        )

        changed = previous_method != source.retrieval_method
        if changed:
            self.session.add(
                SourceHistory(
                    source_id=source.id,
                    previous_method=previous_method,
                    new_method=source.retrieval_method,
                    reason=report.decision.reason,
                    timestamp=report.checked_at,
                )
            )
        await self.session.commit()
        await self.session.refresh(source)
        return changed

    async def assign_api_only(self, sources: Sequence[SourceRecord]) -> None:
        """Route discovery signals without performing any source HTTP checks.

        ``API_ONLY`` 模式不设置下次直连检查时间，避免调度器意外访问来源站点。
        """
        now = datetime.now(timezone.utc)
        for source in sources:
            previous_method = source.retrieval_method
            source.preferred_retrieval = "api"
            source.current_retrieval = "api_search"
            source.retrieval_method = RetrievalMethod.search_api.value
            source.status = SourceStatus.verified.value
            source.qualification_reason = (
                "API_ONLY mode: source monitoring is restricted to configured search APIs"
            )
            source.last_checked = now
            source.next_check_at = None
            if previous_method != source.retrieval_method:
                self.session.add(
                    SourceHistory(
                        source_id=source.id,
                        previous_method=previous_method,
                        new_method=source.retrieval_method,
                        reason=source.qualification_reason,
                        timestamp=now,
                    )
                )
        await self.session.commit()
        for source in sources:
            await self.session.refresh(source)

    async def list_history(self, source_id: str) -> List[SourceHistory]:
        await self.get(source_id)
        statement = (
            select(SourceHistory)
            .where(SourceHistory.source_id == source_id)
            .order_by(SourceHistory.timestamp.desc())
        )
        return list((await self.session.scalars(statement)).all())

    async def apply_classification(
        self, source: SourceRecord, classification: SourceClassification
    ) -> SourceRecord:
        """Store reviewed source classification and blend its reliability score."""

        source.source_type = classification.type.value
        source.country = classification.country
        source.industry_focus = classification.industry_focus
        source.authority_score = classification.authority_score
        baseline = {
            "government": 0.95,
            "company": 0.90,
            "industry_association": 0.85,
            "industry": 0.85,
            "research": 0.85,
            "media": 0.70,
            "unknown": 0.30,
        }.get(classification.type.value, 0.30)
        source.reliability_score = round(
            (baseline * 0.6) + (classification.authority_score * 0.4), 4
        )
        await self.session.commit()
        await self.session.refresh(source)
        return source

    async def update_source_usefulness(
        self,
        source: SourceRecord,
        relevant: bool,
        novel: bool,
        industries: Sequence[str],
        geographies: Sequence[str],
    ) -> SourceRecord:
        """Update outcome counters and recompute the bounded usefulness score."""

        source.relevant_events_count += int(relevant)
        source.novel_events_count += int(novel)
        source.industry_focus = sorted(set(source.industry_focus).union(industries))
        source.geographic_coverage = sorted(
            set(source.geographic_coverage).union(geographies)
        )
        relevance_rate = source.relevant_events_count / max(source.documents_observed, 1)
        novelty_rate = source.novel_events_count / max(source.documents_observed, 1)
        industry_breadth = min(len(source.industry_focus) / 8, 1)
        geography_breadth = min(len(source.geographic_coverage) / 8, 1)
        source.usefulness_score = round(
            (0.45 * relevance_rate)
            + (0.25 * novelty_rate)
            + (0.15 * industry_breadth)
            + (0.15 * geography_breadth),
            4,
        )
        await self.session.commit()
        await self.session.refresh(source)
        return source

    async def source_lists(
        self,
    ) -> Tuple[List[SourceRecord], List[SourceRecord], List[SourceRecord]]:
        crawler = await self.list_sources(RetrievalMethod.crawler, limit=1000)
        search_api = await self.list_sources(RetrievalMethod.search_api, limit=1000)
        inactive = await self.list_sources(
            RetrievalMethod.inactive, status=SourceStatus.inactive, limit=1000
        )
        return crawler, search_api, inactive
