"""Persistence pipeline from search signals to documents and candidate events.

流水线记录每个阶段，明确区分 API 发现信号、公开来源元数据和结构化事件。
"""

from datetime import datetime, timezone
from typing import Dict, Iterable, List, Optional, Protocol, Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    DocumentRecord,
    EventRecord,
    PipelineLog,
    SearchRun,
    SearchStrategy,
    SourceRecord,
)
from app.schemas import EventCreate, SearchResult, SearchRunFeedback
from app.services.registry import normalize_source_url
from app.services.document_processing import search_result_to_document


class EventExtractor(Protocol):
    """Pluggable AI boundary; retrieval details never enter this contract."""

    async def extract(self, document: DocumentRecord) -> List[EventCreate]:
        ...


class EventExtractorUnavailable(RuntimeError):
    """Raised when event extraction is requested without an adapter."""

    pass


class IntelligencePipeline:
    """Orchestrate durable search runs, documents, events, and feedback logs."""

    def __init__(self, session: AsyncSession, extractor: Optional[EventExtractor] = None) -> None:
        self.session = session
        self.extractor = extractor

    async def start_search_run(
        self,
        query: str,
        provider: str,
        retrieval_mode: str,
        strategy_id: Optional[str] = None,
        search_cost: float = 0.0,
    ) -> SearchRun:
        """Create an observable run before calling an external provider."""

        run = SearchRun(
            strategy_id=strategy_id,
            query=query,
            provider=provider,
            retrieval_mode=retrieval_mode,
            search_cost=search_cost,
        )
        self.session.add(run)
        await self.session.flush()
        await self.log(
            run.id,
            "search_strategy",
            "started",
            "Search strategy dispatched to the configured provider",
            {"query": query, "provider": provider, "retrievalMode": retrieval_mode},
        )
        await self.session.commit()
        await self.session.refresh(run)
        return run

    async def list_search_runs(self, limit: int = 200) -> List[SearchRun]:
        """Return the newest durable executions for dashboard observability."""

        bounded = max(1, min(1000, limit))
        statement = (
            select(SearchRun)
            .order_by(SearchRun.started_at.desc(), SearchRun.id.desc())
            .limit(bounded)
        )
        return list((await self.session.scalars(statement)).all())

    async def fail_search_run(
        self,
        run: SearchRun,
        stage: str,
        message: str,
        details: Optional[dict] = None,
    ) -> SearchRun:
        """Close a failed run and persist a sanitized observable failure stage."""

        run.completed_at = datetime.now(timezone.utc)
        await self.log(run.id, stage, "failed", message, details)
        await self.session.commit()
        await self.session.refresh(run)
        return run

    async def create_api_documents(
        self,
        run: SearchRun,
        results: Sequence[SearchResult],
        sources: Sequence[SourceRecord],
        new_sources: int,
    ) -> List[DocumentRecord]:
        """Persist one API document per canonical URL for the current run.

        重复搜索结果被折叠到一个文档，摘要始终标记为未验证的 discovery signal。
        """

        source_by_url = {
            normalize_source_url(source.url): source for source in sources
        }
        result_groups: Dict[str, List[SearchResult]] = {}
        for result in results:
            canonical_url = normalize_source_url(str(result.url))
            result_groups.setdefault(canonical_url, []).append(result)

        source_ids = [source.id for source in sources]
        existing_documents = list(
            (
                await self.session.scalars(
                    select(DocumentRecord)
                    .where(DocumentRecord.source_id.in_(source_ids))
                    .order_by(DocumentRecord.retrieved_at.desc(), DocumentRecord.id.desc())
                )
            ).all()
        ) if source_ids else []
        existing_by_url = {}
        for document in existing_documents:
            canonical_url = normalize_source_url(document.url)
            existing_by_url.setdefault(canonical_url, document)

        documents: List[DocumentRecord] = []
        new_documents = 0
        reused_documents = 0
        for canonical_url, grouped_results in result_groups.items():
            source = source_by_url.get(canonical_url)
            if source is None:
                continue
            existing = existing_by_url.get(canonical_url)
            if existing is not None:
                reused_documents += 1
                continue

            result = grouped_results[0]
            payload = search_result_to_document(result)
            document = DocumentRecord(
                source_id=source.id,
                search_run_id=run.id,
                retrieval_method="api_search",
                **payload.to_record_values(),
            )
            document.metadata_json = {
                **document.metadata_json,
                "snippet_is_verified_fact": False,
                "canonical_url": canonical_url,
                "duplicate_results_collapsed": len(grouped_results) - 1,
            }
            if len(grouped_results) > 1:
                document.metadata_json = {
                    **document.metadata_json,
                    "duplicate_search_result_ids": [
                        duplicate.id for duplicate in grouped_results[1:]
                    ],
                }
            source.documents_observed += 1
            self.session.add(document)
            documents.append(document)
            new_documents += 1

        # Results count is intentionally novel information, not the provider's
        # raw hit count. This keeps progress and repeated-run UI honest.
        run.results_count = len(documents)
        run.new_sources = new_sources
        run.completed_at = datetime.now(timezone.utc)
        await self.log(
            run.id,
            "document_processing",
            "complete",
            "Search results normalized into retrieval-independent documents",
            {
                "documents": len(documents),
                "newDocuments": new_documents,
                "existingDocumentsReused": reused_documents,
                "duplicateResultsSkipped": len(results) - len(documents),
                "previouslySeenResultsSkipped": reused_documents,
                "evidenceLevel": "discovery_signal",
                "snippetsVerified": False,
            },
        )
        await self.session.commit()
        for document in documents:
            await self.session.refresh(document)
        await self.session.refresh(run)
        return documents

    async def create_crawler_document(
        self,
        source: SourceRecord,
        title: str,
        url: str,
        content_available: bool,
        content_hash: Optional[str],
        metadata: dict,
    ) -> DocumentRecord:
        """Persist crawler provenance and hash metadata, never copied full text."""

        document = DocumentRecord(
            source_id=source.id,
            title=title,
            url=url,
            content=None,
            retrieval_method="crawler",
            content_available=content_available,
            evidence_level="public_source_metadata",
            content_hash=content_hash,
            metadata_json=metadata,
        )
        source.documents_observed += 1
        self.session.add(document)
        await self.session.commit()
        await self.session.refresh(document)
        return document

    async def get_document(self, document_id: str) -> DocumentRecord:
        document = await self.session.get(DocumentRecord, document_id)
        if document is None:
            raise LookupError("Document '%s' was not found" % document_id)
        return document

    async def list_documents(self, limit: int = 100) -> List[DocumentRecord]:
        statement = (
            select(DocumentRecord)
            .order_by(DocumentRecord.retrieved_at.desc())
            .limit(limit)
        )
        return list((await self.session.scalars(statement)).all())

    async def create_event(self, payload: EventCreate) -> EventRecord:
        """Create a candidate event and update source/search usefulness metrics.

        只要引用任一 discovery-signal 文档，事件就强制保持 candidate 状态。
        """

        documents = list(
            (
                await self.session.scalars(
                    select(DocumentRecord).where(
                        DocumentRecord.id.in_(payload.source_documents)
                    )
                )
            ).all()
        )
        if len(documents) != len(set(payload.source_documents)):
            raise LookupError("One or more source documents were not found")

        duplicate_count = await self.session.scalar(
            select(func.count(EventRecord.id)).where(
                func.lower(EventRecord.title) == payload.title.lower()
            )
        )
        novel = not bool(duplicate_count)
        event_status = payload.status
        if any(document.evidence_level == "discovery_signal" for document in documents):
            event_status = "candidate"
        event = EventRecord(
            title=payload.title,
            summary=payload.summary,
            event_types=payload.event_types,
            countries=payload.countries,
            continents=payload.continents,
            industries=payload.industries,
            organizations=payload.organizations,
            actions=payload.actions,
            source_documents=payload.source_documents,
            status=event_status,
        )
        self.session.add(event)

        sources = {}
        search_runs = {}
        for document in documents:
            source = await self.session.get(SourceRecord, document.source_id)
            if source:
                sources[source.id] = source
            if document.search_run_id:
                run = await self.session.get(SearchRun, document.search_run_id)
                if run:
                    search_runs[run.id] = run

        for run in search_runs.values():
            run.relevant_events += 1
            run.industries_covered = sorted(
                set(run.industries_covered).union(payload.industries)
            )
            run.value_score = self.search_value(run.relevant_events, run.search_cost)

        for source in sources.values():
            source.relevant_events_count += 1
            source.novel_events_count += int(novel)
            source.industry_focus = sorted(
                set(source.industry_focus).union(payload.industries)
            )
            source.geographic_coverage = sorted(
                set(source.geographic_coverage)
                .union(payload.countries)
                .union(payload.continents)
            )
            self._recompute_usefulness(source)

        await self.session.commit()
        await self.session.refresh(event)
        return event

    async def extract_events(self, document_id: str) -> List[EventRecord]:
        """Invoke the optional extractor and persist its outputs as candidates."""

        if self.extractor is None:
            raise EventExtractorUnavailable(
                "No AI event extractor is configured. The document and event contracts are ready "
                "for a provider adapter."
            )
        document = await self.get_document(document_id)
        if document.search_run_id:
            await self.log(
                document.search_run_id,
                "ai_event_extraction",
                "started",
                "Document submitted to the configured event extractor",
                {"documentId": document.id, "evidenceLevel": document.evidence_level},
            )
            await self.session.commit()
        try:
            payloads = await self.extractor.extract(document)
        except Exception:
            if document.search_run_id:
                await self.log(
                    document.search_run_id,
                    "ai_event_extraction",
                    "failed",
                    "Configured event extractor failed",
                    {"documentId": document.id},
                )
                await self.session.commit()
            raise
        events = []
        for payload in payloads:
            if document.id not in payload.source_documents:
                payload = payload.model_copy(
                    update={
                        "source_documents": [
                            *payload.source_documents,
                            document.id,
                        ]
                    }
                )
            events.append(await self.create_event(payload))
        if document.search_run_id:
            await self.log(
                document.search_run_id,
                "ai_event_extraction",
                "complete",
                "Structured candidate events created",
                {"documentId": document.id, "events": len(events)},
            )
            await self.session.commit()
        return events

    async def apply_search_feedback(
        self, run_id: str, feedback: SearchRunFeedback
    ) -> SearchRun:
        """Apply reviewed outcomes and roll value back into the parent strategy."""

        run = await self.session.get(SearchRun, run_id)
        if run is None:
            raise LookupError("Search run '%s' was not found" % run_id)
        run.relevant_events = feedback.relevant_events
        run.industries_covered = feedback.industries_covered
        if feedback.actual_cost is not None:
            run.search_cost = feedback.actual_cost
        run.value_score = self.search_value(run.relevant_events, run.search_cost)
        if run.strategy_id:
            strategy = await self.session.get(SearchStrategy, run.strategy_id)
            if strategy:
                completed_runs = max(strategy.run_count, 1)
                prior_runs = max(completed_runs - 1, 0)
                total_value = (strategy.value_score * prior_runs) + run.value_score
                strategy.value_score = round(total_value / completed_runs, 4)
        await self.log(
            run.id,
            "search_optimization_feedback",
            "complete",
            "Search value updated from relevant intelligence and actual cost",
            {
                "relevantEvents": run.relevant_events,
                "searchCost": run.search_cost,
                "valueScore": run.value_score,
            },
        )
        await self.session.commit()
        await self.session.refresh(run)
        return run

    async def list_events(self, limit: int = 100) -> List[EventRecord]:
        statement = select(EventRecord).order_by(EventRecord.created_at.desc()).limit(limit)
        return list((await self.session.scalars(statement)).all())

    async def list_logs(self, run_id: str) -> List[PipelineLog]:
        statement = (
            select(PipelineLog)
            .where(PipelineLog.run_id == run_id)
            .order_by(PipelineLog.timestamp.asc())
        )
        return list((await self.session.scalars(statement)).all())

    async def log(
        self,
        run_id: str,
        stage: str,
        status: str,
        message: str,
        details: Optional[dict] = None,
    ) -> PipelineLog:
        entry = PipelineLog(
            run_id=run_id,
            stage=stage,
            status=status,
            message=message,
            details=details or {},
        )
        self.session.add(entry)
        await self.session.flush()
        return entry

    @staticmethod
    def search_value(relevant_intelligence: int, search_cost: float) -> float:
        """Return useful events per cost unit, or a raw count for free searches."""

        if search_cost <= 0:
            return float(relevant_intelligence)
        return round(relevant_intelligence / search_cost, 4)

    @staticmethod
    def _recompute_usefulness(source: SourceRecord) -> None:
        """Blend relevance, novelty, industry breadth, and geographic breadth."""

        documents = max(source.documents_observed, 1)
        relevance_rate = source.relevant_events_count / documents
        novelty_rate = source.novel_events_count / documents
        industry_breadth = min(len(source.industry_focus) / 8, 1)
        geography_breadth = min(len(source.geographic_coverage) / 8, 1)
        source.usefulness_score = round(
            (0.45 * relevance_rate)
            + (0.25 * novelty_rate)
            + (0.15 * industry_breadth)
            + (0.15 * geography_breadth),
            4,
        )
