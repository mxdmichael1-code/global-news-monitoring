"""FastAPI composition root and HTTP routes for the intelligence backend.

此模块组装配置、数据库、搜索提供商、合规检索与治理服务；具体规则保留在服务层。
"""

from contextlib import asynccontextmanager
from datetime import datetime, timezone
import hashlib
from typing import AsyncIterator, Iterable, List, Optional

import httpx
from bs4 import BeautifulSoup
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database import create_database, initialize_database
from app.schemas import (
    DiscoveryIngestRequest,
    DiscoveryRequest,
    DiscoveryResponse,
    DocumentRead,
    EventCreate,
    EventRead,
    AgentCommandRequest,
    AgentCommandResponse,
    AgentActivityWrite,
    AgentContextRead,
    AgentDecisionRead,
    AgentStatus,
    CoverageGap,
    ExpansionRecommendation,
    HealthResponse,
    IntelligenceConfigurationRead,
    IntelligenceConfigurationWrite,
    MonitoringDecision,
    PipelineLogRead,
    ProviderRead,
    RetrievalMetadata,
    RetrievalMode,
    RetrievalOutput,
    RetrievalMethod,
    SearchRunFeedback,
    SearchRunRead,
    SearchStrategyGenerate,
    SearchStrategyRead,
    SourceClassification,
    SourceHistoryRead,
    SourceListItem,
    SourceLists,
    SourceRead,
    SourceStatus,
    StrategyRunRequest,
    StrategyRunResponse,
    SupervisorEvaluation,
    VerificationBatchResult,
)
from app.search.providers import (
    SearchProvider,
    SearchProviderRegistry,
    SearchProviderUnavailable,
    configured_search_provider,
)
from app.services.http_probe import SafeHttpProbeClient
from app.services.crawler import (
    CompliantCrawler,
    PerDomainRateLimiter,
    RateLimitedProbeClient,
)
from app.services.qualification import ProbeClient, SourceQualificationEngine
from app.services.pipeline import (
    EventExtractor,
    EventExtractorUnavailable,
    IntelligencePipeline,
)
from app.services.governance import (
    BudgetExceeded,
    BudgetNotConfigured,
    ConfigurationNotFound,
    DecisionNotFound,
    DecisionStateConflict,
    GovernanceError,
    GovernanceService,
)
from app.services.registry import SourceNotFound, SourceRepository
from app.services.scheduler import VerificationScheduler
from app.services.strategy_registry import (
    SearchStrategyNotFound,
    SearchStrategyRegistry,
)


def create_app(
    settings: Optional[Settings] = None,
    providers: Optional[Iterable[SearchProvider]] = None,
    probe_client: Optional[ProbeClient] = None,
    event_extractor: Optional[EventExtractor] = None,
    compliant_crawler: Optional[CompliantCrawler] = None,
) -> FastAPI:
    """Build an independently configurable application and own its resources.

    可注入 provider、probe、extractor 与 crawler 以便测试；未注入时才创建生产默认实现。
    """

    active_settings = settings or Settings()
    engine, session_factory = create_database(active_settings.database_url)

    # 合规限速边界 / Compliance rate-limit boundary:
    # qualification probes and crawler reads share one per-domain clock.  This
    # prevents two otherwise-safe subsystems from bursting the same publisher.
    shared_rate_limiter = None
    if probe_client is None:
        shared_rate_limiter = PerDomainRateLimiter(
            active_settings.crawler_request_delay_seconds
        )
        active_probe = RateLimitedProbeClient(
            SafeHttpProbeClient(
                user_agent=active_settings.user_agent,
                timeout_seconds=active_settings.request_timeout_seconds,
                max_redirects=active_settings.max_redirects,
                max_probe_bytes=active_settings.max_probe_bytes,
            ),
            shared_rate_limiter,
        )
    else:
        # Tests and embedding applications own their injected probe policy.
        active_probe = probe_client
    qualifier = SourceQualificationEngine(active_probe, active_settings.user_agent)
    crawler_probe = None
    if compliant_crawler is None:
        crawler_probe = SafeHttpProbeClient(
            user_agent=active_settings.user_agent,
            timeout_seconds=active_settings.request_timeout_seconds,
            max_redirects=active_settings.max_redirects,
            max_probe_bytes=active_settings.crawler_max_content_bytes,
        )
        compliant_crawler = CompliantCrawler(
            crawler_probe,
            active_settings.user_agent,
            max_pages=active_settings.crawler_max_pages_per_run,
            minimum_domain_interval_seconds=active_settings.crawler_request_delay_seconds,
            rate_limiter=shared_rate_limiter,
        )
    configured_providers = (
        list(providers)
        if providers is not None
        else [
            configured_search_provider(config)
            for config in active_settings.search_provider_configs
        ]
    )
    provider_registry = SearchProviderRegistry(configured_providers)
    scheduler = VerificationScheduler(
        session_factory=session_factory,
        qualifier=qualifier,
        default_check_frequency_minutes=active_settings.default_check_frequency_minutes,
        interval_seconds=active_settings.scheduler_interval_seconds,
        batch_size=active_settings.scheduler_batch_size,
    )

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        """Initialize durable state, then close every owned async resource."""

        await initialize_database(engine)
        if (
            active_settings.scheduler_enabled
            and active_settings.retrieval_mode == "API_AND_CRAWLER"
        ):
            scheduler.start()
        yield
        await scheduler.stop()
        await provider_registry.aclose()
        await active_probe.aclose()
        await compliant_crawler.aclose()
        await engine.dispose()

    application = FastAPI(
        title=active_settings.app_name,
        version="0.1.0",
        description=(
            "Compliant public-source discovery and retrieval-strategy management. "
            "This service does not bypass authentication, paywalls, CAPTCHA, or robots.txt."
        ),
        lifespan=lifespan,
    )
    application.state.settings = active_settings
    application.state.session_factory = session_factory
    application.state.providers = provider_registry
    application.state.qualifier = qualifier
    application.state.scheduler = scheduler
    application.state.crawler = compliant_crawler

    application.add_middleware(
        CORSMiddleware,
        allow_origins=active_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["Content-Type", "Authorization"],
    )

    async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
        """Provide one transaction-capable session per dependency scope."""

        async with request.app.state.session_factory() as session:
            yield session

    async def get_repository(
        request: Request, session: AsyncSession = Depends(get_session)
    ) -> SourceRepository:
        return SourceRepository(
            session, request.app.state.settings.default_check_frequency_minutes
        )

    async def get_pipeline(
        session: AsyncSession = Depends(get_session),
    ) -> IntelligencePipeline:
        return IntelligencePipeline(session, event_extractor)

    async def get_governance(
        session: AsyncSession = Depends(get_session),
    ) -> GovernanceService:
        return GovernanceService(session)

    async def get_strategy_registry(
        session: AsyncSession = Depends(get_session),
    ) -> SearchStrategyRegistry:
        return SearchStrategyRegistry(session)

    @application.exception_handler(SourceNotFound)
    async def source_not_found_handler(
        request: Request, exc: SourceNotFound
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @application.exception_handler(SearchProviderUnavailable)
    async def provider_unavailable_handler(
        request: Request, exc: SearchProviderUnavailable
    ) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @application.exception_handler(BudgetExceeded)
    async def budget_exceeded_handler(
        request: Request, exc: BudgetExceeded
    ) -> JSONResponse:
        return JSONResponse(status_code=402, content={"detail": str(exc)})

    @application.exception_handler(BudgetNotConfigured)
    async def budget_not_configured_handler(
        request: Request, exc: BudgetNotConfigured
    ) -> JSONResponse:
        return JSONResponse(status_code=402, content={"detail": str(exc)})

    @application.exception_handler(SearchStrategyNotFound)
    async def strategy_not_found_handler(
        request: Request, exc: SearchStrategyNotFound
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @application.exception_handler(DecisionStateConflict)
    async def decision_conflict_handler(
        request: Request, exc: DecisionStateConflict
    ) -> JSONResponse:
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    @application.exception_handler(GovernanceError)
    async def governance_error_handler(
        request: Request, exc: GovernanceError
    ) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    @application.exception_handler(ConfigurationNotFound)
    async def configuration_not_found_handler(
        request: Request, exc: ConfigurationNotFound
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @application.exception_handler(DecisionNotFound)
    async def decision_not_found_handler(
        request: Request, exc: DecisionNotFound
    ) -> JSONResponse:
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    @application.get("/", include_in_schema=False)
    async def root() -> dict:
        return {
            "service": active_settings.app_name,
            "docs": "/docs",
            "complianceMode": "public-only",
        }

    @application.get(
        "%s/health" % active_settings.api_prefix, response_model=HealthResponse
    )
    async def health() -> HealthResponse:
        return HealthResponse(
            status="ok",
            service=active_settings.app_name,
            compliance_mode="public-only",
            retrieval_mode=active_settings.retrieval_mode,
        )

    @application.get(
        "%s/search-providers" % active_settings.api_prefix,
        response_model=List[ProviderRead],
    )
    async def search_providers(request: Request) -> List[ProviderRead]:
        return [ProviderRead(name=name) for name in request.app.state.providers.names()]

    @application.get(
        "%s/intelligence/configuration" % active_settings.api_prefix,
        response_model=IntelligenceConfigurationRead,
    )
    async def get_intelligence_configuration(
        governance: GovernanceService = Depends(get_governance),
    ) -> IntelligenceConfigurationRead:
        configuration = await governance.get_configuration(seed_if_missing=True)
        return configuration.model_copy(
            update={"retrieval_mode": RetrievalMode(active_settings.retrieval_mode)}
        )

    @application.put(
        "%s/intelligence/configuration" % active_settings.api_prefix,
        response_model=IntelligenceConfigurationRead,
    )
    async def put_intelligence_configuration(
        payload: IntelligenceConfigurationWrite,
        governance: GovernanceService = Depends(get_governance),
    ) -> IntelligenceConfigurationRead:
        configuration = await governance.put_configuration(payload)
        return configuration.model_copy(
            update={"retrieval_mode": RetrievalMode(active_settings.retrieval_mode)}
        )

    @application.get(
        "%s/agents/status" % active_settings.api_prefix,
        response_model=List[AgentStatus],
    )
    async def agent_statuses(
        governance: GovernanceService = Depends(get_governance),
    ) -> List[AgentStatus]:
        return await governance.get_agent_statuses()

    @application.post(
        "%s/agents/activity" % active_settings.api_prefix,
        response_model=AgentContextRead,
        status_code=201,
    )
    async def record_agent_activity(
        payload: AgentActivityWrite,
        governance: GovernanceService = Depends(get_governance),
    ):
        context_payload = dict(payload.payload)
        context_payload.update(
            {"status": payload.status, "currentTask": payload.current_task}
        )
        context = await governance.save_agent_context(
            payload.agent,
            payload.context_type,
            payload.current_task,
            context_payload,
            payload.outcome,
        )
        if payload.decision and payload.reason and payload.expected_impact:
            await governance.record_agent_decision(
                payload.agent,
                payload.decision,
                payload.reason,
                context_payload,
                payload.expected_impact,
                payload.actions,
                payload.decision_approval_status,
            )
        return context

    @application.post(
        "%s/agents/command" % active_settings.api_prefix,
        response_model=AgentCommandResponse,
    )
    async def agent_command(
        payload: AgentCommandRequest,
        governance: GovernanceService = Depends(get_governance),
    ) -> AgentCommandResponse:
        return await governance.interpret_command(payload.message)

    @application.get(
        "%s/agents/coverage-gaps" % active_settings.api_prefix,
        response_model=List[CoverageGap],
    )
    async def coverage_gaps(
        governance: GovernanceService = Depends(get_governance),
    ) -> List[CoverageGap]:
        return await governance.get_coverage_gaps()

    @application.get(
        "%s/agents/recommendations" % active_settings.api_prefix,
        response_model=List[ExpansionRecommendation],
    )
    async def expansion_recommendations(
        limit: int = Query(default=100, ge=1, le=250),
        governance: GovernanceService = Depends(get_governance),
    ) -> List[ExpansionRecommendation]:
        return await governance.get_recommendations(limit=limit)

    @application.post(
        "%s/agents/supervisor/evaluate" % active_settings.api_prefix,
        response_model=SupervisorEvaluation,
    )
    async def evaluate_supervisor(
        governance: GovernanceService = Depends(get_governance),
    ) -> SupervisorEvaluation:
        return await governance.evaluate_supervisor()

    @application.get(
        "%s/decisions" % active_settings.api_prefix,
        response_model=List[AgentDecisionRead],
    )
    async def list_agent_decisions(
        approval_status: Optional[str] = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
        governance: GovernanceService = Depends(get_governance),
    ):
        return await governance.list_decisions(
            approval_status=approval_status, limit=limit
        )

    @application.post(
        "%s/decisions/{decision_id}/approve" % active_settings.api_prefix,
        response_model=AgentDecisionRead,
    )
    async def approve_agent_decision(
        decision_id: str,
        governance: GovernanceService = Depends(get_governance),
    ):
        return await governance.approve_decision(decision_id)

    @application.post(
        "%s/decisions/{decision_id}/reject" % active_settings.api_prefix,
        response_model=AgentDecisionRead,
    )
    async def reject_agent_decision(
        decision_id: str,
        governance: GovernanceService = Depends(get_governance),
    ):
        return await governance.reject_decision(decision_id)

    async def qualify_records(
        sources, repository: SourceRepository, request: Request
    ) -> None:
        """Qualify and persist each discovered source under crawler-enabled mode."""

        for source in sources:
            report = await request.app.state.qualifier.qualify(source)
            await repository.apply_qualification(source, report)

    # 搜索策略 / Search strategy generation, selection, execution, and feedback.
    @application.post(
        "%s/search-strategies/generate" % active_settings.api_prefix,
        response_model=List[SearchStrategyRead],
        status_code=201,
    )
    async def generate_search_strategies(
        payload: SearchStrategyGenerate,
        exploration_ratio: float = Query(default=0.30, ge=0, le=1),
        strategies: SearchStrategyRegistry = Depends(get_strategy_registry),
    ):
        return await strategies.generate(payload, exploration_ratio)

    @application.post(
        "%s/agents/search-strategy/recommend" % active_settings.api_prefix,
        response_model=List[SearchStrategyRead],
        status_code=201,
        description=(
            "Generates approval-ready query candidates from the configured objective and "
            "weighted priorities; it does not execute them."
        ),
    )
    async def recommend_search_strategies(
        governance: GovernanceService = Depends(get_governance),
        strategies: SearchStrategyRegistry = Depends(get_strategy_registry),
    ):
        configuration = await governance.get_configuration(seed_if_missing=True)
        topic_parts = [configuration.objective_type, *configuration.focus[:2]]
        payload = SearchStrategyGenerate(
            topic=" ".join(part for part in topic_parts if part),
            geographies=[
                item.region
                for item in configuration.regions
                if item.enabled and item.weight > 0
            ],
            industries=[
                item.industry
                for item in configuration.industries
                if item.enabled and item.weight > 0
            ],
            frequency="daily",
            max_queries=20,
        )
        records = await strategies.generate(payload, configuration.exploration_ratio)
        region_weights = {
            item.region.casefold(): item.weight
            for item in configuration.regions
            if item.enabled
        }
        industry_weights = {
            item.industry.casefold(): item.weight
            for item in configuration.industries
            if item.enabled
        }
        for record in records:
            weights = [
                region_weights[value.casefold()]
                for value in record.geographies
                if value.casefold() in region_weights
            ] + [
                industry_weights[value.casefold()]
                for value in record.industries
                if value.casefold() in industry_weights
            ]
            record.priority_score = round(
                (sum(weights) / len(weights) / 100) if weights else 0.0,
                4,
            )
        await strategies.session.commit()
        return records

    @application.get(
        "%s/search-strategies" % active_settings.api_prefix,
        response_model=List[SearchStrategyRead],
    )
    async def list_search_strategies(
        active: Optional[bool] = Query(default=None),
        limit: int = Query(default=500, ge=1, le=1000),
        strategies: SearchStrategyRegistry = Depends(get_strategy_registry),
    ):
        return await strategies.list(active=active, limit=limit)

    @application.get(
        "%s/search-strategies/next" % active_settings.api_prefix,
        response_model=List[SearchStrategyRead],
    )
    async def next_search_strategy_mix(
        limit: int = Query(default=10, ge=1, le=100),
        exploration_ratio: float = Query(default=0.30, ge=0, le=1),
        strategies: SearchStrategyRegistry = Depends(get_strategy_registry),
    ):
        return await strategies.next_mix(limit, exploration_ratio)

    @application.post(
        "%s/search-strategies/{strategy_id}/run" % active_settings.api_prefix,
        response_model=StrategyRunResponse,
    )
    async def run_search_strategy(
        strategy_id: str,
        payload: StrategyRunRequest,
        request: Request,
        strategies: SearchStrategyRegistry = Depends(get_strategy_registry),
        repository: SourceRepository = Depends(get_repository),
        pipeline: IntelligencePipeline = Depends(get_pipeline),
        governance: GovernanceService = Depends(get_governance),
    ) -> StrategyRunResponse:
        if payload.extract_events and event_extractor is None:
            raise HTTPException(
                status_code=503,
                detail="No AI event extractor is configured",
            )
        strategy = await strategies.get(strategy_id)
        provider = request.app.state.providers.get(payload.provider)
        if payload.estimated_cost > 0:
            await governance.get_configuration(seed_if_missing=True)
            await governance.budgets.ensure_available(
                provider.name, payload.estimated_cost
            )

        run = await pipeline.start_search_run(
            query=strategy.query,
            provider=provider.name,
            retrieval_mode=active_settings.retrieval_mode,
            strategy_id=strategy.id,
            search_cost=payload.estimated_cost,
        )
        try:
            results = (
                await provider.search(
                    strategy.query,
                    region=(strategy.geographies[0] if strategy.geographies else None),
                    industry=(strategy.industries[0] if strategy.industries else None),
                )
            )[:100]
        except (httpx.HTTPError, TypeError, ValueError) as exc:
            invalid_response = not isinstance(exc, httpx.HTTPError)
            await pipeline.fail_search_run(
                run,
                "search_api",
                (
                    "Configured search provider returned an invalid response"
                    if invalid_response
                    else "Configured search provider request failed"
                ),
                {
                    "provider": provider.name,
                    "failureKind": (
                        "invalid_response" if invalid_response else "transport"
                    ),
                    "errorType": type(exc).__name__,
                },
            )
            raise HTTPException(
                status_code=502,
                detail=(
                    "Search API returned an invalid response"
                    if invalid_response
                    else "Search API request failed"
                ),
            ) from exc

        await pipeline.log(
            run.id,
            "search_api",
            "complete",
            "Search provider returned discovery signals",
            {"provider": provider.name, "results": len(results)},
        )
        if payload.estimated_cost > 0:
            await governance.record_budget_usage(
                provider.name,
                payload.estimated_cost,
                "Search strategy execution",
                search_run_id=run.id,
            )

        sources = await repository.ingest_search_results(
            results,
            region=(strategy.geographies[0] if strategy.geographies else None)
            if not payload.country
            else None,
            industry=(strategy.industries[0] if strategy.industries else None),
            country=payload.country,
            continent=payload.continent,
        )
        new_sources = repository.last_new_sources_count
        await pipeline.log(
            run.id,
            "source_registry",
            "complete",
            "Discovery results reconciled with the source registry",
            {"sources": len(sources), "newSources": new_sources},
        )
        # 模式隔离 / Mode isolation: API_ONLY must never perform a robots probe
        # or source-site request.  It only stores API discovery documents.
        if active_settings.retrieval_mode == "API_ONLY":
            await repository.assign_api_only(sources)
        else:
            await qualify_records(sources, repository, request)
        await pipeline.log(
            run.id,
            "retrieval_routing",
            "complete",
            "Sources routed under the active retrieval mode",
            {"retrievalMode": active_settings.retrieval_mode},
        )

        documents = await pipeline.create_api_documents(
            run, results, sources, new_sources
        )
        strategy.run_count += 1
        await pipeline.session.commit()
        if payload.extract_events:
            for document in documents:
                await pipeline.extract_events(document.id)
        await pipeline.session.refresh(run)
        return StrategyRunResponse(run=run, sources=sources, documents=documents)

    @application.post(
        "%s/search-runs/{run_id}/feedback" % active_settings.api_prefix,
        response_model=SearchRunRead,
    )
    async def apply_search_run_feedback(
        run_id: str,
        payload: SearchRunFeedback,
        pipeline: IntelligencePipeline = Depends(get_pipeline),
    ):
        try:
            return await pipeline.apply_search_feedback(run_id, payload)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @application.get(
        "%s/search-runs" % active_settings.api_prefix,
        response_model=List[SearchRunRead],
    )
    async def list_search_runs(
        limit: int = Query(default=200, ge=1, le=1000),
        pipeline: IntelligencePipeline = Depends(get_pipeline),
    ):
        return await pipeline.list_search_runs(limit)

    @application.get(
        "%s/pipeline-runs/{run_id}/logs" % active_settings.api_prefix,
        response_model=List[PipelineLogRead],
    )
    async def pipeline_logs(
        run_id: str, pipeline: IntelligencePipeline = Depends(get_pipeline)
    ):
        return await pipeline.list_logs(run_id)

    # 直接发现 / Direct search discovery and trusted external-result ingestion.
    @application.post(
        "%s/discovery/search" % active_settings.api_prefix,
        response_model=DiscoveryResponse,
        status_code=201,
    )
    async def discover_sources(
        payload: DiscoveryRequest,
        request: Request,
        repository: SourceRepository = Depends(get_repository),
        governance: GovernanceService = Depends(get_governance),
    ) -> DiscoveryResponse:
        provider = request.app.state.providers.get(payload.provider)
        if payload.estimated_cost > 0:
            await governance.get_configuration(seed_if_missing=True)
            await governance.budgets.ensure_available(
                provider.name, payload.estimated_cost
            )
        try:
            results = (
                await provider.search(
                    payload.query, region=payload.region, industry=payload.industry
                )
            )[:100]
        except (httpx.HTTPError, TypeError, ValueError) as exc:
            invalid_response = not isinstance(exc, httpx.HTTPError)
            raise HTTPException(
                status_code=502,
                detail=(
                    "Search API returned an invalid response"
                    if invalid_response
                    else "Search API request failed"
                ),
            ) from exc
        if payload.estimated_cost > 0:
            await governance.record_budget_usage(
                provider.name,
                payload.estimated_cost,
                "Direct source discovery search",
            )
        sources = await repository.ingest_search_results(
            results, region=payload.region, industry=payload.industry
        )
        if active_settings.retrieval_mode == "API_ONLY":
            await repository.assign_api_only(sources)
        elif payload.qualify:
            await qualify_records(sources, repository, request)
        return DiscoveryResponse(results=results, sources=sources)

    @application.post(
        "%s/discovery/ingest" % active_settings.api_prefix,
        response_model=DiscoveryResponse,
        status_code=201,
    )
    async def ingest_discovery_results(
        payload: DiscoveryIngestRequest,
        request: Request,
        repository: SourceRepository = Depends(get_repository),
    ) -> DiscoveryResponse:
        sources = await repository.ingest_search_results(
            payload.results, region=payload.region, industry=payload.industry
        )
        if active_settings.retrieval_mode == "API_ONLY":
            await repository.assign_api_only(sources)
        elif payload.qualify:
            await qualify_records(sources, repository, request)
        return DiscoveryResponse(results=payload.results, sources=sources)

    @application.get(
        "%s/sources" % active_settings.api_prefix, response_model=List[SourceRead]
    )
    async def list_sources(
        retrieval_method: Optional[RetrievalMethod] = Query(default=None),
        status: Optional[SourceStatus] = Query(default=None),
        limit: int = Query(default=100, ge=1, le=1000),
        offset: int = Query(default=0, ge=0),
        repository: SourceRepository = Depends(get_repository),
    ):
        return await repository.list_sources(
            retrieval_method=retrieval_method, status=status, limit=limit, offset=offset
        )

    @application.get(
        "%s/sources/{source_id}" % active_settings.api_prefix,
        response_model=SourceRead,
    )
    async def get_source(
        source_id: str, repository: SourceRepository = Depends(get_repository)
    ):
        return await repository.get(source_id)

    async def requalify(
        source_id: str, request: Request, repository: SourceRepository
    ) -> MonitoringDecision:
        """Refresh policy state; API-only mode cannot issue source-site requests."""

        if active_settings.retrieval_mode != "API_AND_CRAWLER":
            raise HTTPException(
                status_code=409,
                detail="Source qualification and crawling are disabled in API_ONLY mode",
            )
        source = await repository.get(source_id)
        report = await request.app.state.qualifier.qualify(source)
        await repository.apply_qualification(source, report)
        return MonitoringDecision(
            source_id=source.id,
            retrieval_method=report.decision.method,
            status=report.decision.status,
            reason=report.decision.reason,
            checked_at=report.checked_at,
        )

    @application.post(
        "%s/sources/{source_id}/qualify" % active_settings.api_prefix,
        response_model=MonitoringDecision,
    )
    async def qualify_source(
        source_id: str,
        request: Request,
        repository: SourceRepository = Depends(get_repository),
    ) -> MonitoringDecision:
        return await requalify(source_id, request, repository)

    @application.post(
        "%s/sources/{source_id}/preflight" % active_settings.api_prefix,
        response_model=MonitoringDecision,
        description=(
            "Mandatory crawler preflight: re-checks robots.txt and public access, then "
            "downgrades to search_api or inactive when the crawler is no longer valid."
        ),
    )
    async def retrieval_preflight(
        source_id: str,
        request: Request,
        repository: SourceRepository = Depends(get_repository),
    ) -> MonitoringDecision:
        return await requalify(source_id, request, repository)

    @application.get(
        "%s/sources/{source_id}/history" % active_settings.api_prefix,
        response_model=List[SourceHistoryRead],
    )
    async def source_history(
        source_id: str, repository: SourceRepository = Depends(get_repository)
    ):
        return await repository.list_history(source_id)

    @application.put(
        "%s/sources/{source_id}/classification" % active_settings.api_prefix,
        response_model=SourceRead,
        description=(
            "Stores a source-only classification produced by a future classifier. "
            "No article or event classification is performed by this service."
        ),
    )
    async def store_source_classification(
        source_id: str,
        payload: SourceClassification,
        repository: SourceRepository = Depends(get_repository),
    ):
        source = await repository.get(source_id)
        return await repository.apply_classification(source, payload)

    # 合规检索 / Requalification is mandatory immediately before retrieval.
    @application.post(
        "%s/sources/{source_id}/retrieve" % active_settings.api_prefix,
        response_model=RetrievalOutput,
        description=(
            "Retrieves one qualified public source page with rate limiting and HTTP "
            "validators. Full copied page content is not persisted."
        ),
    )
    async def retrieve_source(
        source_id: str,
        request: Request,
        repository: SourceRepository = Depends(get_repository),
        pipeline: IntelligencePipeline = Depends(get_pipeline),
    ) -> RetrievalOutput:
        # 强制预检 / Mandatory preflight: every retrieval re-checks the current
        # robots and public-access state; an old crawler decision is not trusted.
        decision = await requalify(source_id, request, repository)
        source = await repository.get(source_id)
        if decision.retrieval_method != RetrievalMethod.crawler:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Crawler retrieval is not currently permitted",
                    "retrievalMethod": decision.retrieval_method.value,
                    "reason": decision.reason,
                },
            )

        batch = await request.app.state.crawler.crawl(source)
        if not batch.pages:
            reason = batch.skipped[0].reason if batch.skipped else "no_public_page"
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Crawler preflight did not yield a retrievable page",
                    "reason": reason,
                },
            )
        page = batch.pages[0]
        if page.error:
            raise HTTPException(
                status_code=502,
                detail={"message": "Public source retrieval failed", "reason": page.error},
            )

        retrieved_at = datetime.now(timezone.utc)
        source.etag = page.validator.etag
        source.last_modified_header = page.validator.last_modified
        source.last_retrieved_at = retrieved_at
        title = source.name
        published_date = None
        content_available = bool(page.body) and not page.not_modified
        if content_available:
            content_type = page.headers.get("content-type", "").lower()
            if "html" in content_type:
                soup = BeautifulSoup(page.body, "html.parser")
                if soup.title and soup.title.string:
                    title = " ".join(soup.title.string.split())[:700]
                published = soup.find(
                    "meta", attrs={"property": "article:published_time"}
                ) or soup.find("meta", attrs={"name": "date"})
                if published and published.get("content"):
                    published_date = str(published.get("content"))[:100]
            # 存储边界 / Storage boundary: retain a hash and metadata for change
            # detection and provenance, not a copied full-article database.
            content_hash = hashlib.sha256(page.body).hexdigest()
            await pipeline.create_crawler_document(
                source=source,
                title=title,
                url=page.final_url or source.url,
                content_available=True,
                content_hash=content_hash,
                metadata={
                    "httpStatus": page.status_code,
                    "etag": page.validator.etag,
                    "lastModified": page.validator.last_modified,
                    "fullContentPersisted": False,
                },
            )
        else:
            await repository.session.commit()

        return RetrievalOutput(
            source=source.name,
            url=page.final_url or source.url,
            retrieval_method=RetrievalMethod.crawler,
            retrieved_at=retrieved_at,
            content_available=content_available,
            metadata=RetrievalMetadata(
                title=title,
                published_date=published_date,
                etag=page.validator.etag,
                last_modified=page.validator.last_modified,
                not_modified=page.not_modified,
                reason=("HTTP 304 Not Modified" if page.not_modified else None),
            ),
        )

    def list_item(source) -> SourceListItem:
        """Project a source row into the compact routing-list representation."""

        return SourceListItem(
            id=source.id,
            name=source.name,
            domain=source.domain,
            url=source.url,
            method=source.retrieval_method,
            robots=source.robots_status,
            access=source.access_status,
            confidence=source.source_confidence,
            reason=source.qualification_reason,
            last_checked=source.last_checked,
        )

    @application.get(
        "%s/source-lists" % active_settings.api_prefix, response_model=SourceLists
    )
    async def source_lists(
        repository: SourceRepository = Depends(get_repository),
    ) -> SourceLists:
        crawler, search_api, inactive = await repository.source_lists()
        return SourceLists(
            crawl_preferred=[list_item(source) for source in crawler],
            api_preferred=[list_item(source) for source in search_api],
            inactive=[list_item(source) for source in inactive],
        )

    @application.post(
        "%s/scheduler/run" % active_settings.api_prefix,
        response_model=VerificationBatchResult,
    )
    async def run_scheduler(request: Request) -> VerificationBatchResult:
        if active_settings.retrieval_mode != "API_AND_CRAWLER":
            raise HTTPException(
                status_code=409,
                detail="Source verification scheduler is disabled in API_ONLY mode",
            )
        checked, changed, source_ids = await request.app.state.scheduler.run_once()
        return VerificationBatchResult(
            checked=checked, changed=changed, source_ids=source_ids
        )

    # 证据与事件 / Stored document provenance and candidate-event endpoints.
    @application.get(
        "%s/documents" % active_settings.api_prefix, response_model=List[DocumentRead]
    )
    async def list_documents(
        limit: int = Query(default=100, ge=1, le=1000),
        pipeline: IntelligencePipeline = Depends(get_pipeline),
    ):
        return await pipeline.list_documents(limit)

    @application.get(
        "%s/documents/{document_id}" % active_settings.api_prefix,
        response_model=DocumentRead,
    )
    async def get_document(
        document_id: str, pipeline: IntelligencePipeline = Depends(get_pipeline)
    ):
        try:
            return await pipeline.get_document(document_id)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @application.post(
        "%s/documents/{document_id}/extract" % active_settings.api_prefix,
        response_model=List[EventRead],
        description="Invokes the configured source-independent AI event extractor.",
    )
    async def extract_document_events(
        document_id: str, pipeline: IntelligencePipeline = Depends(get_pipeline)
    ):
        try:
            return await pipeline.extract_events(document_id)
        except EventExtractorUnavailable as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @application.get(
        "%s/events" % active_settings.api_prefix, response_model=List[EventRead]
    )
    async def list_events(
        limit: int = Query(default=100, ge=1, le=1000),
        pipeline: IntelligencePipeline = Depends(get_pipeline),
    ):
        return await pipeline.list_events(limit)

    @application.post(
        "%s/events" % active_settings.api_prefix,
        response_model=EventRead,
        status_code=201,
        description=(
            "Stores structured event output from a configured extractor or reviewed human input."
        ),
    )
    async def create_event(
        payload: EventCreate, pipeline: IntelligencePipeline = Depends(get_pipeline)
    ):
        try:
            return await pipeline.create_event(payload)
        except LookupError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    return application


app = create_app()
