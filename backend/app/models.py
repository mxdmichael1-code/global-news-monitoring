"""SQLAlchemy persistence models for sources, retrieval, governance, and agents.

模型使用字符串状态与 JSON 集合保持 SQLite 兼容性，输入输出约束由 ``schemas`` 层提供。
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from uuid import uuid4

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.ext.mutable import MutableDict, MutableList
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp for ORM defaults."""

    return datetime.now(timezone.utc)


def new_id() -> str:
    """Generate the string UUID format shared by all persisted entities."""

    return str(uuid4())


class Base(DeclarativeBase):
    """Declarative metadata root used during database initialization."""

    pass


class SourceRecord(Base):
    """Canonical source plus its latest qualification and usefulness state.

    这是来源注册表的主记录：它不保存文章全文，但保存路由与审计所需状态。
    """

    __tablename__ = "source_registry"
    __table_args__ = (
        UniqueConstraint("normalized_url", name="uq_source_registry_normalized_url"),
        CheckConstraint(
            "retrieval_method IN ('crawler', 'search_api', 'inactive')",
            name="ck_source_registry_retrieval_method",
        ),
        CheckConstraint(
            "status IN ('candidate', 'verified', 'inactive')",
            name="ck_source_registry_status",
        ),
        Index("idx_source_registry_domain", "domain"),
        Index("idx_source_registry_method_status", "retrieval_method", "status"),
        Index("idx_source_registry_next_check", "next_check_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    domain: Mapped[str] = mapped_column(String(253), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    normalized_url: Mapped[str] = mapped_column(Text, nullable=False)
    country: Mapped[Optional[str]] = mapped_column(String(120))
    continent: Mapped[Optional[str]] = mapped_column(String(120))
    language: Mapped[Optional[str]] = mapped_column(String(40))
    source_type: Mapped[str] = mapped_column(String(40), default="unknown", nullable=False)
    discovery_method: Mapped[str] = mapped_column(String(40), default="search_api", nullable=False)
    discovery_provider: Mapped[Optional[str]] = mapped_column(String(120))
    source_confidence: Mapped[Optional[float]] = mapped_column(Float)
    reliability_score: Mapped[float] = mapped_column(Float, default=0.30, nullable=False)
    usefulness_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    preferred_retrieval: Mapped[str] = mapped_column(String(40), default="api", nullable=False)
    current_retrieval: Mapped[str] = mapped_column(
        String(40), default="api_search", nullable=False
    )
    retrieval_method: Mapped[str] = mapped_column(String(40), default="inactive", nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="candidate", nullable=False)
    search_usable: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    robots_status: Mapped[str] = mapped_column(String(40), default="unknown", nullable=False)
    robots_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    access_status: Mapped[str] = mapped_column(String(40), default="unavailable", nullable=False)
    access_checked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    availability: Mapped[Dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON),
        default=lambda: {"rss": False, "sitemap": False, "api": False},
        nullable=False,
    )
    content_extraction_possible: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    qualification_reason: Mapped[Optional[str]] = mapped_column(Text)
    last_checked: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    next_check_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    check_frequency_minutes: Mapped[int] = mapped_column(Integer, default=720, nullable=False)

    industry_focus: Mapped[List[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    authority_score: Mapped[Optional[float]] = mapped_column(Float)
    documents_observed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    relevant_events_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    novel_events_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    geographic_coverage: Mapped[List[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    etag: Mapped[Optional[str]] = mapped_column(String(500))
    last_modified_header: Mapped[Optional[str]] = mapped_column(String(500))
    last_retrieved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    history: Mapped[List["SourceHistory"]] = relationship(
        back_populates="source", cascade="all, delete-orphan"
    )


class SourceHistory(Base):
    """Append-only audit entry for retrieval-method transitions."""

    __tablename__ = "source_history"
    __table_args__ = (Index("idx_source_history_source_timestamp", "source_id", "timestamp"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_registry.id", ondelete="CASCADE"), nullable=False
    )
    previous_method: Mapped[str] = mapped_column(String(40), nullable=False)
    new_method: Mapped[str] = mapped_column(String(40), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )

    source: Mapped[SourceRecord] = relationship(back_populates="history")


class SearchStrategy(Base):
    """Persisted query candidate and its exploit/explore performance metrics."""

    __tablename__ = "search_strategy"
    __table_args__ = (
        Index("idx_search_strategy_active_value", "active", "value_score"),
        Index("idx_search_strategy_created", "created_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    topic: Mapped[str] = mapped_column(String(300), nullable=False)
    geographies: Mapped[List[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    industries: Mapped[List[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    query: Mapped[str] = mapped_column(Text, nullable=False)
    frequency: Mapped[str] = mapped_column(String(80), default="daily", nullable=False)
    exploration: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    value_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    priority_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    run_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class SearchRun(Base):
    """One external search execution with cost and reviewed-value outcomes."""

    __tablename__ = "search_run"
    __table_args__ = (
        Index("idx_search_run_strategy_started", "strategy_id", "started_at"),
        Index("idx_search_run_provider_started", "provider", "started_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    strategy_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("search_strategy.id", ondelete="SET NULL")
    )
    query: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(String(120), nullable=False)
    retrieval_mode: Mapped[str] = mapped_column(String(40), nullable=False)
    results_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    relevant_events: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    new_sources: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    industries_covered: Mapped[List[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    search_cost: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    value_score: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class PipelineLog(Base):
    """Ordered, structured observability record for a pipeline run."""

    __tablename__ = "pipeline_log"
    __table_args__ = (Index("idx_pipeline_log_run_timestamp", "run_id", "timestamp"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(String(36), nullable=False)
    stage: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[Dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON), default=dict, nullable=False
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class DocumentRecord(Base):
    """Retrieval-neutral evidence record linked to a source and optional run.

    ``evidence_level`` 区分搜索摘要与公开来源元数据，避免下游混淆证据强度。
    """

    __tablename__ = "document"
    __table_args__ = (
        Index("idx_document_source_retrieved", "source_id", "retrieved_at"),
        Index("idx_document_search_run", "search_run_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    source_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("source_registry.id", ondelete="CASCADE"), nullable=False
    )
    search_run_id: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("search_run.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(700), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    snippet: Mapped[Optional[str]] = mapped_column(Text)
    content: Mapped[Optional[str]] = mapped_column(Text)
    published_date: Mapped[Optional[str]] = mapped_column(String(100))
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    retrieval_method: Mapped[str] = mapped_column(String(40), nullable=False)
    content_available: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    evidence_level: Mapped[str] = mapped_column(
        String(40), default="discovery_signal", nullable=False
    )
    content_hash: Mapped[Optional[str]] = mapped_column(String(64))
    metadata_json: Mapped[Dict[str, Any]] = mapped_column(
        "metadata", MutableDict.as_mutable(JSON), default=dict, nullable=False
    )


class EventRecord(Base):
    """Structured candidate intelligence event with document provenance."""

    __tablename__ = "event"
    __table_args__ = (Index("idx_event_created", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    title: Mapped[str] = mapped_column(String(700), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    event_types: Mapped[List[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    countries: Mapped[List[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    continents: Mapped[List[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    industries: Mapped[List[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    organizations: Mapped[List[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    actions: Mapped[List[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    source_documents: Mapped[List[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    status: Mapped[str] = mapped_column(String(40), default="candidate", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class IntelligenceConfiguration(Base):
    """Top-level objective and governance behavior for one configuration."""

    __tablename__ = "intelligence_configuration"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default="default")
    objective_type: Mapped[str] = mapped_column(
        String(80), default="Market Expansion", nullable=False
    )
    objective: Mapped[str] = mapped_column(Text, default="", nullable=False)
    focus: Mapped[List[str]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    exploration_ratio: Mapped[float] = mapped_column(Float, default=0.30, nullable=False)
    supervisor_auto_approve: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )


class RegionPriority(Base):
    """Weighted geographic target belonging to a configuration."""

    __tablename__ = "region_priority"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    configuration_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("intelligence_configuration.id", ondelete="CASCADE")
    )
    region: Mapped[str] = mapped_column(String(160), nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class IndustryPriority(Base):
    """Weighted industry target belonging to a configuration."""

    __tablename__ = "industry_priority"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    configuration_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("intelligence_configuration.id", ondelete="CASCADE")
    )
    industry: Mapped[str] = mapped_column(String(160), nullable=False)
    weight: Mapped[float] = mapped_column(Float, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class SourcePreference(Base):
    """Relative preference for a source category."""

    __tablename__ = "source_preference"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    configuration_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("intelligence_configuration.id", ondelete="CASCADE")
    )
    source_type: Mapped[str] = mapped_column(String(80), nullable=False)
    priority: Mapped[int] = mapped_column(Integer, nullable=False)


class RetrievalBudget(Base):
    """Per-provider monthly spending limit and current accounting period."""

    __tablename__ = "retrieval_budget"
    __table_args__ = (
        UniqueConstraint(
            "configuration_id",
            "provider",
            name="uq_retrieval_budget_configuration_provider",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    configuration_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("intelligence_configuration.id", ondelete="CASCADE")
    )
    provider: Mapped[str] = mapped_column(String(120), nullable=False)
    monthly_limit: Mapped[float] = mapped_column(Float, nullable=False)
    current_usage: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    priority: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    allocation_percent: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    usage_period: Mapped[str] = mapped_column(String(7), default="", nullable=False)


class BudgetLedger(Base):
    """Immutable spend entry supporting auditable budget totals."""

    __tablename__ = "budget_ledger"
    __table_args__ = (Index("idx_budget_ledger_provider_timestamp", "provider", "timestamp"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    configuration_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("intelligence_configuration.id", ondelete="CASCADE")
    )
    provider: Mapped[str] = mapped_column(String(120), nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    search_run_id: Mapped[Optional[str]] = mapped_column(String(36))
    description: Mapped[str] = mapped_column(Text, nullable=False)
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class AgentContext(Base):
    """Bounded persisted context explaining an agent's prior work."""

    __tablename__ = "agent_context"
    __table_args__ = (Index("idx_agent_context_agent_created", "agent", "created_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    agent: Mapped[str] = mapped_column(String(120), nullable=False)
    context_type: Mapped[str] = mapped_column(String(80), nullable=False)
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[Optional[str]] = mapped_column(Text)
    payload: Mapped[Dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON), default=dict, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class AgentDecision(Base):
    """Approval-gated agent proposal, rationale, impact, and actions.

    决策记录只表示提案与审批状态，本模型本身不执行 ``actions``。
    """

    __tablename__ = "agent_decision"
    __table_args__ = (Index("idx_agent_decision_timestamp", "timestamp"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    agent: Mapped[str] = mapped_column(String(120), nullable=False)
    decision: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    input_context: Mapped[Dict[str, Any]] = mapped_column(
        MutableDict.as_mutable(JSON), default=dict, nullable=False
    )
    expected_impact: Mapped[str] = mapped_column(Text, nullable=False)
    cost_impact: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    approval_status: Mapped[str] = mapped_column(
        String(40), default="pending", nullable=False
    )
    actions: Mapped[List[Dict[str, Any]]] = mapped_column(
        MutableList.as_mutable(JSON), default=list, nullable=False
    )
    timestamp: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
