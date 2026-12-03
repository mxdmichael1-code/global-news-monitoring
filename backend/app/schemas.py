"""Validated API contracts shared by FastAPI routes and service boundaries.

对外 JSON 默认使用 camelCase，内部 Python 使用 snake_case；枚举限制所有持久化状态。
"""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import uuid4

from pydantic import (
    AliasChoices,
    AnyHttpUrl,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
)


def to_camel(value: str) -> str:
    """Convert an internal snake_case field name to its JSON camelCase alias."""

    first, *rest = value.split("_")
    return first + "".join(part.capitalize() for part in rest)


class ApiModel(BaseModel):
    """Base contract supporting ORM reads and both JSON/Python field names."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


# 共享状态词汇 / Shared state vocabulary used by APIs and database rows.
class SourceType(str, Enum):
    government = "government"
    company = "company"
    media = "media"
    industry_association = "industry_association"
    research = "research"
    industry = "industry"
    unknown = "unknown"


class RetrievalMode(str, Enum):
    api_only = "API_ONLY"
    api_and_crawler = "API_AND_CRAWLER"


class RetrievalMethod(str, Enum):
    crawler = "crawler"
    search_api = "search_api"
    inactive = "inactive"


class DocumentRetrievalMethod(str, Enum):
    api_search = "api_search"
    crawler = "crawler"


class SourceStatus(str, Enum):
    candidate = "candidate"
    verified = "verified"
    inactive = "inactive"


class RobotsStatus(str, Enum):
    allowed = "allowed"
    blocked = "blocked"
    not_found = "not_found"
    unknown = "unknown"


class AccessStatus(str, Enum):
    public = "public"
    restricted = "restricted"
    unavailable = "unavailable"


class SearchResult(ApiModel):
    """One provider discovery signal, not a verified article or fact.

    ``retrieval_confidence`` 表示搜索结果匹配度，不等于来源真实性或事件置信度。
    """

    id: str = Field(default_factory=lambda: str(uuid4()))
    title: str = Field(min_length=1, max_length=500)
    url: AnyHttpUrl
    snippet: Optional[str] = None
    source_name: Optional[str] = None
    published_date: Optional[str] = None
    language: Optional[str] = None
    provider: str = Field(min_length=1, max_length=120)
    retrieval_confidence: float = Field(
        default=0.5,
        ge=0,
        le=1,
        validation_alias=AliasChoices("retrievalConfidence", "confidence"),
        serialization_alias="retrievalConfidence",
    )

    @property
    def confidence(self) -> float:
        """Compatibility accessor for the first registry contract."""
        return self.retrieval_confidence


# 发现与来源注册 / Discovery input and source-registry output contracts.
class DiscoveryRequest(ApiModel):
    query: str = Field(min_length=2, max_length=500)
    region: Optional[str] = Field(default=None, max_length=120)
    industry: Optional[str] = Field(default=None, max_length=160)
    provider: Optional[str] = Field(default=None, max_length=120)
    qualify: bool = False
    estimated_cost: float = Field(default=0.0, ge=0)


class DiscoveryIngestRequest(ApiModel):
    results: List[SearchResult] = Field(min_length=1, max_length=100)
    region: Optional[str] = Field(default=None, max_length=120)
    industry: Optional[str] = Field(default=None, max_length=160)
    qualify: bool = False


class Availability(ApiModel):
    rss: bool = False
    sitemap: bool = False
    api: bool = False


class SourceCreate(ApiModel):
    name: str = Field(min_length=1, max_length=300)
    url: AnyHttpUrl
    country: Optional[str] = Field(default=None, max_length=120)
    continent: Optional[str] = Field(default=None, max_length=120)
    language: Optional[str] = Field(default=None, max_length=40)
    source_type: SourceType = SourceType.unknown
    source_confidence: Optional[float] = Field(default=None, ge=0, le=1)
    discovery_provider: Optional[str] = Field(default="manual_import", max_length=120)
    search_usable: bool = False
    check_frequency_minutes: int = Field(default=720, ge=15, le=43_200)


class SourceRead(ApiModel):
    """Complete public view of a source's identity and latest routing state."""

    id: str
    name: str
    domain: str
    url: str
    country: Optional[str]
    continent: Optional[str]
    language: Optional[str]
    source_type: SourceType
    discovery_method: str
    discovery_provider: Optional[str]
    source_confidence: Optional[float]
    reliability_score: float
    usefulness_score: float
    preferred_retrieval: str
    current_retrieval: str
    retrieval_method: RetrievalMethod
    status: SourceStatus
    search_usable: bool
    robots_status: RobotsStatus
    robots_checked_at: Optional[datetime]
    access_status: AccessStatus
    access_checked_at: Optional[datetime]
    availability: Availability
    content_extraction_possible: bool
    qualification_reason: Optional[str]
    last_checked: Optional[datetime]
    next_check_at: Optional[datetime]
    check_frequency_minutes: int
    industry_focus: List[str]
    authority_score: Optional[float]
    documents_observed: int
    relevant_events_count: int
    novel_events_count: int
    geographic_coverage: List[str]
    etag: Optional[str]
    last_modified_header: Optional[str]
    last_retrieved_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime


class DiscoveryResponse(ApiModel):
    results: List[SearchResult]
    sources: List[SourceRead]


class SourceHistoryRead(ApiModel):
    id: str
    source_id: str
    previous_method: RetrievalMethod
    new_method: RetrievalMethod
    reason: str
    timestamp: datetime


class SourceListItem(ApiModel):
    id: str
    name: str
    domain: str
    url: str
    method: RetrievalMethod
    robots: RobotsStatus
    access: AccessStatus
    confidence: Optional[float]
    reason: Optional[str]
    last_checked: Optional[datetime]


class SourceLists(ApiModel):
    crawl_preferred: List[SourceListItem]
    api_preferred: List[SourceListItem]
    inactive: List[SourceListItem]


class MonitoringDecision(ApiModel):
    source_id: str
    retrieval_method: RetrievalMethod
    status: SourceStatus
    reason: str
    checked_at: datetime


class VerificationBatchResult(ApiModel):
    checked: int
    changed: int
    source_ids: List[str]


# 检索编排 / Retrieval and monitoring result contracts.
class ProviderRead(ApiModel):
    name: str


class RetrievalMetadata(ApiModel):
    title: Optional[str] = None
    published_date: Optional[str] = None
    etag: Optional[str] = None
    last_modified: Optional[str] = None
    not_modified: bool = False
    reason: Optional[str] = None


class RetrievalOutput(ApiModel):
    source: str
    url: AnyHttpUrl
    retrieval_method: RetrievalMethod
    retrieved_at: datetime
    content_available: bool
    metadata: RetrievalMetadata


# 搜索策略与流水线 / Search-strategy and pipeline contracts.
class SearchStrategyGenerate(ApiModel):
    topic: str = Field(min_length=2, max_length=300)
    geographies: List[str] = Field(default_factory=list, max_length=50)
    industries: List[str] = Field(default_factory=list, max_length=50)
    frequency: str = Field(default="daily", max_length=80)
    max_queries: int = Field(default=20, ge=1, le=100)


class SearchStrategyRead(ApiModel):
    id: str
    topic: str
    geographies: List[str]
    industries: List[str]
    query: str
    frequency: str
    exploration: bool
    active: bool
    value_score: float
    priority_score: float
    run_count: int
    created_at: datetime
    updated_at: datetime


class StrategyRunRequest(ApiModel):
    provider: Optional[str] = None
    estimated_cost: float = Field(default=0.0, ge=0)
    extract_events: bool = False
    country: Optional[str] = Field(default=None, max_length=120)
    continent: Optional[str] = Field(default=None, max_length=120)


class SearchRunRead(ApiModel):
    id: str
    strategy_id: Optional[str]
    query: str
    provider: str
    retrieval_mode: RetrievalMode
    results_count: int
    relevant_events: int
    new_sources: int
    industries_covered: List[str]
    search_cost: float
    value_score: float
    started_at: datetime
    completed_at: Optional[datetime]


class SearchRunFeedback(ApiModel):
    relevant_events: int = Field(ge=0)
    industries_covered: List[str] = Field(default_factory=list)
    actual_cost: Optional[float] = Field(default=None, ge=0)


class PipelineLogRead(ApiModel):
    id: str
    run_id: str
    stage: str
    status: str
    message: str
    details: Dict[str, Any]
    timestamp: datetime


class DocumentRead(ApiModel):
    """Retrieval-neutral document with provenance and explicit evidence level."""

    id: str
    source_id: str
    search_run_id: Optional[str]
    title: str
    url: str
    snippet: Optional[str]
    content: Optional[str]
    published_date: Optional[str]
    retrieved_at: datetime
    retrieval_method: DocumentRetrievalMethod
    content_available: bool
    evidence_level: str
    content_hash: Optional[str]
    metadata_json: Dict[str, Any]


class StrategyRunResponse(ApiModel):
    run: SearchRunRead
    sources: List[SourceRead]
    documents: List[DocumentRead]


class EventCreate(ApiModel):
    """Structured event payload that must cite at least one stored document."""

    title: str = Field(min_length=2, max_length=700)
    summary: str = Field(min_length=2)
    event_types: List[str] = Field(default_factory=list)
    countries: List[str] = Field(default_factory=list)
    continents: List[str] = Field(default_factory=list)
    industries: List[str] = Field(default_factory=list)
    organizations: List[str] = Field(default_factory=list)
    actions: List[str] = Field(default_factory=list)
    source_documents: List[str] = Field(min_length=1)
    status: str = "candidate"


class EventRead(EventCreate):
    id: str
    created_at: datetime


# 治理配置与预算 / Governance configuration and budget contracts.
class RegionPriorityInput(ApiModel):
    region: str = Field(min_length=1, max_length=160)
    weight: float = Field(ge=0, le=100)
    enabled: bool = True


class IndustryPriorityInput(ApiModel):
    industry: str = Field(min_length=1, max_length=160)
    weight: float = Field(ge=0, le=100)
    enabled: bool = True


class SourcePreferenceInput(ApiModel):
    source_type: str = Field(min_length=1, max_length=80)
    priority: int = Field(ge=1, le=5)


class RetrievalBudgetInput(ApiModel):
    provider: str = Field(min_length=1, max_length=120)
    monthly_limit: float = Field(ge=0)
    current_usage: float = Field(default=0, ge=0)
    priority: int = Field(default=1, ge=1, le=5)
    allocation_percent: float = Field(default=0, ge=0, le=100)


class IntelligenceConfigurationWrite(ApiModel):
    """Atomic writable configuration validated again by the service layer."""

    objective_type: str = Field(min_length=1, max_length=80)
    objective: str = Field(max_length=2_000)
    focus: List[str] = Field(default_factory=list, max_length=30)
    regions: List[RegionPriorityInput] = Field(default_factory=list, max_length=100)
    industries: List[IndustryPriorityInput] = Field(default_factory=list, max_length=100)
    source_preferences: List[SourcePreferenceInput] = Field(
        default_factory=list, max_length=30
    )
    budgets: List[RetrievalBudgetInput] = Field(default_factory=list, max_length=30)
    exploration_ratio: float = Field(default=0.30, ge=0, le=1)
    supervisor_auto_approve: bool = False


class IntelligenceConfigurationRead(IntelligenceConfigurationWrite):
    id: str
    created_at: datetime
    updated_at: datetime
    retrieval_mode: RetrievalMode = RetrievalMode.api_only


class BudgetStatus(ApiModel):
    provider: str
    monthly_limit: float
    current_usage: float
    remaining: float
    usage_percent: float
    allocation_percent: float


class CoverageGap(ApiModel):
    dimension: str
    name: str
    target_percent: float
    actual_percent: float
    gap_percent: float
    recommendation: str


# 代理提案与审批 / Agent proposal and approval-view contracts.
class AgentAction(ApiModel):
    agent: str
    action: str
    parameters: Dict[str, Any] = Field(default_factory=dict)


class AgentDecisionRead(ApiModel):
    """Persisted proposal; listed actions are not executed by serialization."""

    id: str
    agent: str
    decision: str
    reason: str
    input_context: Dict[str, Any]
    expected_impact: str
    cost_impact: float
    approval_status: str
    actions: List[Dict[str, Any]]
    timestamp: datetime


class AgentContextRead(ApiModel):
    id: str
    agent: str
    context_type: str
    summary: str
    outcome: Optional[str]
    payload: Dict[str, Any]
    created_at: datetime


class AgentActivityWrite(ApiModel):
    """Observable activity emitted by one functional search agent."""

    agent: str = Field(min_length=2, max_length=120)
    status: str = Field(min_length=2, max_length=40)
    current_task: str = Field(min_length=2, max_length=1_000)
    context_type: str = Field(default="search_activity", max_length=80)
    outcome: Optional[str] = Field(default=None, max_length=1_000)
    payload: Dict[str, Any] = Field(default_factory=dict)
    decision: Optional[str] = Field(default=None, max_length=2_000)
    reason: Optional[str] = Field(default=None, max_length=2_000)
    expected_impact: Optional[str] = Field(default=None, max_length=2_000)
    actions: List[Dict[str, Any]] = Field(default_factory=list, max_length=10)
    decision_approval_status: str = Field(default="auto-approved", max_length=40)


class SupervisorEvaluation(ApiModel):
    decision: AgentDecisionRead
    coverage_gaps: List[CoverageGap]
    budget_status: List[BudgetStatus]


class AgentCommandRequest(ApiModel):
    message: str = Field(min_length=2, max_length=2_000)


class AgentCommandResponse(ApiModel):
    response: str
    proposed_decision: Optional[AgentDecisionRead] = None
    requires_approval: bool = True


class AgentStatus(ApiModel):
    agent: str
    status: str
    current_task: str


class ExpansionRecommendation(ApiModel):
    source_event_id: str
    related_areas: List[str]
    recommended_queries: List[str]
    reason: str


class SourceClassification(ApiModel):
    """Contract for a later source-only classifier; no article classification occurs here.

    只允许更新来源类型、国家、行业与权威度，不接收文章内容。
    """

    type: SourceType
    country: Optional[str] = None
    industry_focus: List[str] = Field(default_factory=list)
    authority_score: float = Field(ge=0, le=1)

    @field_validator("industry_focus")
    @classmethod
    def clean_industry_focus(cls, values: List[str]) -> List[str]:
        return [value.strip() for value in values if value.strip()]


class HealthResponse(ApiModel):
    status: str
    service: str
    compliance_mode: str
    retrieval_mode: RetrievalMode
