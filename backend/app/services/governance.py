"""Deterministic governance services for intelligence configuration and agents.

The services in this module deliberately stop at proposing and approving work.
They never execute searches or mutate configured priorities as a side effect of
an agent recommendation or natural-language command.

治理层只验证配置、核算覆盖与预算、保存待审批建议；不会因自然语言命令而直接执行搜索或修改优先级。
"""

from __future__ import annotations

import math
import re
from itertools import combinations
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from sqlalchemy import case, delete, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AgentContext,
    AgentDecision,
    BudgetLedger,
    EventRecord,
    IndustryPriority,
    IntelligenceConfiguration,
    RegionPriority,
    RetrievalBudget,
    SourcePreference,
    utc_now,
)
from app.schemas import (
    AgentCommandResponse,
    AgentDecisionRead,
    AgentStatus,
    BudgetStatus,
    CoverageGap,
    ExpansionRecommendation,
    IndustryPriorityInput,
    IntelligenceConfigurationRead,
    IntelligenceConfigurationWrite,
    RegionPriorityInput,
    RetrievalBudgetInput,
    SourcePreferenceInput,
    SupervisorEvaluation,
)


DEFAULT_CONFIGURATION_ID = "default"
EXPECTED_WEIGHT_TOTAL = 100.0
WEIGHT_TOTAL_TOLERANCE = 0.5
MAX_EVENT_SAMPLE = 5_000
MAX_DECISION_PAGE = 500
MAX_CONTEXT_PAGE = 500
MAX_RECOMMENDATIONS = 250
APPROVAL_STATES = frozenset(
    {"pending", "approved", "rejected", "auto-approved"}
)


class GovernanceError(ValueError):
    """Base class for a client-correctable governance error."""


class ConfigurationNotFound(LookupError):
    pass


class ConfigurationConflict(GovernanceError):
    pass


class WeightValidationError(GovernanceError):
    pass


class BudgetNotConfigured(GovernanceError):
    pass


class BudgetExceeded(GovernanceError):
    def __init__(self, provider: str, requested: float, remaining: float) -> None:
        self.provider = provider
        self.requested = requested
        self.remaining = remaining
        super().__init__(
            "Provider '%s' has %.2f remaining; %.2f was requested"
            % (provider, remaining, requested)
        )


class DecisionNotFound(LookupError):
    pass


class DecisionStateConflict(GovernanceError):
    pass


def _clean(value: str) -> str:
    return " ".join(value.strip().split())


def _key(value: str) -> str:
    return _clean(value).casefold()


def _finite_number(value: float, field: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise GovernanceError("%s must be a finite number" % field)
    return number


def _bounded_limit(value: int, maximum: int, field: str = "limit") -> int:
    if value < 1 or value > maximum:
        raise GovernanceError("%s must be between 1 and %d" % (field, maximum))
    return value


def _unique_strings(values: Iterable[str], limit: Optional[int] = None) -> List[str]:
    unique: List[str] = []
    seen = set()
    for raw_value in values:
        value = _clean(str(raw_value))
        normalized = value.casefold()
        if not value or normalized in seen:
            continue
        seen.add(normalized)
        unique.append(value)
        if limit is not None and len(unique) >= limit:
            break
    return unique


def validate_enabled_weights(
    priorities: Sequence[Any], dimension: str, name_attribute: str
) -> None:
    """Validate names, ranges, duplicates, and the enabled total for a dimension."""

    seen = set()
    enabled_total = 0.0
    enabled_count = 0
    for priority in priorities:
        name = _clean(str(getattr(priority, name_attribute)))
        if not name:
            raise WeightValidationError("%s priority names cannot be blank" % dimension)
        normalized = name.casefold()
        if normalized in seen:
            raise WeightValidationError(
                "Duplicate %s priority '%s'" % (dimension, name)
            )
        seen.add(normalized)

        weight = _finite_number(priority.weight, "%s weight" % dimension)
        if weight < 0 or weight > 100:
            raise WeightValidationError(
                "%s weight for '%s' must be between 0 and 100" % (dimension, name)
            )
        if bool(priority.enabled):
            enabled_total += weight
            enabled_count += 1

    if enabled_count and not math.isclose(
        enabled_total,
        EXPECTED_WEIGHT_TOTAL,
        rel_tol=0.0,
        abs_tol=WEIGHT_TOTAL_TOLERANCE,
    ):
        raise WeightValidationError(
            "Enabled %s weights must total %.1f +/- %.1f; got %.2f"
            % (
                dimension,
                EXPECTED_WEIGHT_TOTAL,
                WEIGHT_TOTAL_TOLERANCE,
                enabled_total,
            )
        )


def default_configuration_payload() -> IntelligenceConfigurationWrite:
    """Return a fresh, deterministic configuration suitable for local seeding."""

    return IntelligenceConfigurationWrite(
        objective_type="Market Expansion",
        objective=(
            "Identify evidence-backed cross-border market expansion opportunities "
            "while preserving balanced geographic and industry coverage."
        ),
        focus=["Policy", "Investment", "Supply Chain"],
        regions=[
            RegionPriorityInput(region="Europe", weight=25),
            RegionPriorityInput(region="Asia", weight=30),
            RegionPriorityInput(region="North America", weight=15),
            RegionPriorityInput(region="Middle East", weight=10),
            RegionPriorityInput(region="Africa", weight=5),
            RegionPriorityInput(region="Latin America", weight=10),
            RegionPriorityInput(region="Oceania", weight=5),
        ],
        industries=[
            IndustryPriorityInput(industry="AI Infrastructure", weight=30),
            IndustryPriorityInput(industry="Semiconductors", weight=25),
            IndustryPriorityInput(industry="Energy Storage", weight=20),
            IndustryPriorityInput(industry="Automotive", weight=15),
            IndustryPriorityInput(industry="Healthcare", weight=10),
        ],
        source_preferences=[
            SourcePreferenceInput(source_type="government", priority=5),
            SourcePreferenceInput(source_type="company", priority=5),
            SourcePreferenceInput(source_type="research", priority=4),
            SourcePreferenceInput(source_type="industry_association", priority=3),
            SourcePreferenceInput(source_type="media", priority=3),
            SourcePreferenceInput(source_type="social_media", priority=1),
        ],
        budgets=[
            RetrievalBudgetInput(
                provider="search_api",
                monthly_limit=1_000,
                current_usage=0,
                priority=5,
                allocation_percent=100,
            )
        ],
        exploration_ratio=0.30,
        supervisor_auto_approve=False,
    )


class ConfigurationService:
    """CRUD and aggregate validation for intelligence configurations.

    所有子项在一次事务中整体替换，避免读到半更新的权重集合。
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    @staticmethod
    def validate(payload: IntelligenceConfigurationWrite) -> None:
        if not _clean(payload.objective_type):
            raise GovernanceError("objective_type cannot be blank")
        validate_enabled_weights(payload.regions, "region", "region")
        validate_enabled_weights(payload.industries, "industry", "industry")

        source_types = set()
        for preference in payload.source_preferences:
            source_type = _key(preference.source_type)
            if not source_type:
                raise GovernanceError("Source preference types cannot be blank")
            if source_type in source_types:
                raise GovernanceError(
                    "Duplicate source preference '%s'" % preference.source_type
                )
            source_types.add(source_type)

        providers = set()
        allocation_total = 0.0
        for budget in payload.budgets:
            provider = _key(budget.provider)
            if not provider:
                raise GovernanceError("Budget providers cannot be blank")
            if provider in providers:
                raise GovernanceError("Duplicate budget provider '%s'" % budget.provider)
            providers.add(provider)
            monthly_limit = _finite_number(budget.monthly_limit, "monthly_limit")
            current_usage = _finite_number(budget.current_usage, "current_usage")
            allocation = _finite_number(
                budget.allocation_percent, "allocation_percent"
            )
            if monthly_limit < 0 or current_usage < 0:
                raise GovernanceError("Budget limits and usage cannot be negative")
            if current_usage > monthly_limit + 1e-9:
                raise GovernanceError(
                    "Current usage for '%s' exceeds its monthly limit"
                    % budget.provider
                )
            if allocation < 0 or allocation > 100:
                raise GovernanceError("Budget allocation must be between 0 and 100")
            allocation_total += allocation
        if allocation_total > 100 + WEIGHT_TOTAL_TOLERANCE:
            raise GovernanceError(
                "Budget allocation percentages cannot exceed 100; got %.2f"
                % allocation_total
            )

        exploration_ratio = _finite_number(
            payload.exploration_ratio, "exploration_ratio"
        )
        if exploration_ratio < 0 or exploration_ratio > 1:
            raise GovernanceError("exploration_ratio must be between 0 and 1")

    async def seed_defaults(
        self, configuration_id: str = DEFAULT_CONFIGURATION_ID
    ) -> IntelligenceConfigurationRead:
        existing = await self.session.get(IntelligenceConfiguration, configuration_id)
        if existing is None:
            try:
                return await self.create(
                    default_configuration_payload(), configuration_id
                )
            except ConfigurationConflict:
                # Another request may have seeded the same singleton after our read.
                return await self.get(configuration_id)
        return await self.get(configuration_id)

    async def create(
        self,
        payload: IntelligenceConfigurationWrite,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
    ) -> IntelligenceConfigurationRead:
        if await self.session.get(IntelligenceConfiguration, configuration_id) is not None:
            raise ConfigurationConflict(
                "Configuration '%s' already exists" % configuration_id
            )
        return await self._write(payload, configuration_id, require_existing=False)

    async def update(
        self,
        payload: IntelligenceConfigurationWrite,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
    ) -> IntelligenceConfigurationRead:
        return await self._write(payload, configuration_id, require_existing=True)

    async def upsert(
        self,
        payload: IntelligenceConfigurationWrite,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
    ) -> IntelligenceConfigurationRead:
        return await self._write(payload, configuration_id, require_existing=None)

    async def get(
        self, configuration_id: str = DEFAULT_CONFIGURATION_ID
    ) -> IntelligenceConfigurationRead:
        configuration = await self.session.get(
            IntelligenceConfiguration, configuration_id
        )
        if configuration is None:
            raise ConfigurationNotFound(
                "Configuration '%s' was not found" % configuration_id
            )
        return await self._to_schema(configuration)

    async def list(self, limit: int = 100) -> List[IntelligenceConfigurationRead]:
        limit = _bounded_limit(limit, 500)
        configurations = list(
            (
                await self.session.scalars(
                    select(IntelligenceConfiguration)
                    .order_by(IntelligenceConfiguration.id.asc())
                    .limit(limit)
                )
            ).all()
        )
        return [await self._to_schema(item) for item in configurations]

    async def delete(self, configuration_id: str) -> None:
        configuration = await self.session.get(
            IntelligenceConfiguration, configuration_id
        )
        if configuration is None:
            raise ConfigurationNotFound(
                "Configuration '%s' was not found" % configuration_id
            )
        try:
            for model in (
                RegionPriority,
                IndustryPriority,
                SourcePreference,
                RetrievalBudget,
            ):
                await self.session.execute(
                    delete(model).where(model.configuration_id == configuration_id)
                )
            await self.session.delete(configuration)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    async def priorities(
        self, configuration_id: str = DEFAULT_CONFIGURATION_ID
    ) -> Tuple[List[RegionPriority], List[IndustryPriority]]:
        if await self.session.get(IntelligenceConfiguration, configuration_id) is None:
            raise ConfigurationNotFound(
                "Configuration '%s' was not found" % configuration_id
            )
        regions = list(
            (
                await self.session.scalars(
                    select(RegionPriority).where(
                        RegionPriority.configuration_id == configuration_id
                    )
                )
            ).all()
        )
        industries = list(
            (
                await self.session.scalars(
                    select(IndustryPriority).where(
                        IndustryPriority.configuration_id == configuration_id
                    )
                )
            ).all()
        )
        return regions, industries

    async def _write(
        self,
        payload: IntelligenceConfigurationWrite,
        configuration_id: str,
        require_existing: Optional[bool],
    ) -> IntelligenceConfigurationRead:
        self.validate(payload)
        configuration_id = _clean(configuration_id)
        if not configuration_id or len(configuration_id) > 36:
            raise GovernanceError("configuration_id must contain 1 to 36 characters")

        configuration = await self.session.get(
            IntelligenceConfiguration, configuration_id
        )
        if require_existing is True and configuration is None:
            raise ConfigurationNotFound(
                "Configuration '%s' was not found" % configuration_id
            )
        if require_existing is False and configuration is not None:
            raise ConfigurationConflict(
                "Configuration '%s' already exists" % configuration_id
            )

        try:
            if configuration is None:
                configuration = IntelligenceConfiguration(id=configuration_id)
                self.session.add(configuration)
                await self.session.flush()
            else:
                for model in (
                    RegionPriority,
                    IndustryPriority,
                    SourcePreference,
                    RetrievalBudget,
                ):
                    await self.session.execute(
                        delete(model).where(model.configuration_id == configuration_id)
                    )

            configuration.objective_type = _clean(payload.objective_type)
            configuration.objective = payload.objective.strip()
            configuration.focus = _unique_strings(payload.focus, limit=30)
            configuration.exploration_ratio = float(payload.exploration_ratio)
            configuration.supervisor_auto_approve = bool(
                payload.supervisor_auto_approve
            )
            configuration.updated_at = utc_now()

            self.session.add_all(
                [
                    RegionPriority(
                        configuration_id=configuration_id,
                        region=_clean(item.region),
                        weight=float(item.weight),
                        enabled=bool(item.enabled),
                    )
                    for item in payload.regions
                ]
                + [
                    IndustryPriority(
                        configuration_id=configuration_id,
                        industry=_clean(item.industry),
                        weight=float(item.weight),
                        enabled=bool(item.enabled),
                    )
                    for item in payload.industries
                ]
                + [
                    SourcePreference(
                        configuration_id=configuration_id,
                        source_type=_clean(item.source_type),
                        priority=int(item.priority),
                    )
                    for item in payload.source_preferences
                ]
                + [
                    RetrievalBudget(
                        configuration_id=configuration_id,
                        provider=_clean(item.provider),
                        monthly_limit=float(item.monthly_limit),
                        current_usage=float(item.current_usage),
                        priority=int(item.priority),
                        allocation_percent=float(item.allocation_percent),
                        usage_period=utc_now().strftime("%Y-%m"),
                    )
                    for item in payload.budgets
                ]
            )
            await self.session.commit()
        except IntegrityError as exc:
            await self.session.rollback()
            raise ConfigurationConflict(
                "Configuration conflicts with an existing unique provider or identifier"
            ) from exc
        except Exception:
            await self.session.rollback()
            raise
        return await self.get(configuration_id)

    async def _to_schema(
        self, configuration: IntelligenceConfiguration
    ) -> IntelligenceConfigurationRead:
        configuration_id = configuration.id
        regions, industries = await self.priorities(configuration_id)
        preferences = list(
            (
                await self.session.scalars(
                    select(SourcePreference).where(
                        SourcePreference.configuration_id == configuration_id
                    )
                )
            ).all()
        )
        budgets = list(
            (
                await self.session.scalars(
                    select(RetrievalBudget).where(
                        RetrievalBudget.configuration_id == configuration_id
                    )
                )
            ).all()
        )

        regions.sort(key=lambda item: (-item.weight, item.region.casefold()))
        industries.sort(key=lambda item: (-item.weight, item.industry.casefold()))
        preferences.sort(key=lambda item: (-item.priority, item.source_type.casefold()))
        budgets.sort(key=lambda item: (-item.priority, item.provider.casefold()))
        current_period = utc_now().strftime("%Y-%m")
        return IntelligenceConfigurationRead(
            id=configuration.id,
            objective_type=configuration.objective_type,
            objective=configuration.objective,
            focus=list(configuration.focus or []),
            regions=[RegionPriorityInput.model_validate(item) for item in regions],
            industries=[
                IndustryPriorityInput.model_validate(item) for item in industries
            ],
            source_preferences=[
                SourcePreferenceInput.model_validate(item) for item in preferences
            ],
            budgets=[
                RetrievalBudgetInput(
                    provider=item.provider,
                    monthly_limit=item.monthly_limit,
                    current_usage=(
                        item.current_usage
                        if not item.usage_period or item.usage_period == current_period
                        else 0.0
                    ),
                    priority=item.priority,
                    allocation_percent=item.allocation_percent,
                )
                for item in budgets
            ],
            exploration_ratio=configuration.exploration_ratio,
            supervisor_auto_approve=configuration.supervisor_auto_approve,
            created_at=configuration.created_at,
            updated_at=configuration.updated_at,
        )


class BudgetService:
    """Enforce provider limits and write an append-only spend ledger.

    当月使用量以台账为可审计依据，支出检查和记账在同一事务中完成。
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def statuses(
        self, configuration_id: str = DEFAULT_CONFIGURATION_ID
    ) -> List[BudgetStatus]:
        budgets = list(
            (
                await self.session.scalars(
                    select(RetrievalBudget).where(
                        RetrievalBudget.configuration_id == configuration_id
                    )
                )
            ).all()
        )
        budgets.sort(key=lambda item: (-item.priority, item.provider.casefold()))
        current_period = self._current_period()
        return [self._status(item, current_period) for item in budgets]

    async def ensure_available(
        self,
        provider: str,
        amount: float,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
    ) -> RetrievalBudget:
        amount = self._validate_amount(amount)
        budget = await self._get_budget(provider, configuration_id, for_update=False)
        current_usage = self._effective_usage(budget, self._current_period())
        remaining = max(0.0, budget.monthly_limit - current_usage)
        if amount > remaining + 1e-9:
            raise BudgetExceeded(budget.provider, amount, remaining)
        return budget

    async def record_spend(
        self,
        provider: str,
        amount: float,
        description: str,
        search_run_id: Optional[str] = None,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
    ) -> BudgetLedger:
        amount = self._validate_amount(amount)
        description = _clean(description)
        if not description:
            raise GovernanceError("A ledger description is required")
        try:
            provider = _clean(provider)
            current_period = self._current_period()
            effective_usage = case(
                (
                    or_(
                        RetrievalBudget.usage_period == "",
                        RetrievalBudget.usage_period == current_period,
                    ),
                    RetrievalBudget.current_usage,
                ),
                else_=0.0,
            )
            result = await self.session.execute(
                update(RetrievalBudget)
                .where(
                    RetrievalBudget.configuration_id == configuration_id,
                    RetrievalBudget.provider == provider,
                    effective_usage + amount <= RetrievalBudget.monthly_limit + 1e-9,
                )
                .values(
                    current_usage=effective_usage + amount,
                    usage_period=current_period,
                )
                .returning(RetrievalBudget.id)
            )
            budget_id = result.scalar_one_or_none()
            if budget_id is None:
                budget = await self._get_budget(
                    provider, configuration_id, for_update=False
                )
                current_usage = self._effective_usage(budget, current_period)
                remaining = max(0.0, budget.monthly_limit - current_usage)
                raise BudgetExceeded(budget.provider, amount, remaining)
            budget = await self.session.get(RetrievalBudget, budget_id)
            if budget is None:
                raise BudgetNotConfigured(
                    "Budget '%s' disappeared during spend recording" % provider
                )
            ledger = BudgetLedger(
                configuration_id=configuration_id,
                provider=budget.provider,
                amount=amount,
                search_run_id=search_run_id,
                description=description,
            )
            self.session.add(ledger)
            await self.session.commit()
            await self.session.refresh(ledger)
            return ledger
        except Exception:
            await self.session.rollback()
            raise

    async def list_ledger(
        self, provider: Optional[str] = None, limit: int = 100
    ) -> List[BudgetLedger]:
        limit = _bounded_limit(limit, 1_000)
        statement = select(BudgetLedger)
        if provider:
            statement = statement.where(BudgetLedger.provider == _clean(provider))
        statement = statement.order_by(
            BudgetLedger.timestamp.desc(), BudgetLedger.id.desc()
        ).limit(limit)
        return list((await self.session.scalars(statement)).all())

    async def _get_budget(
        self, provider: str, configuration_id: str, for_update: bool
    ) -> RetrievalBudget:
        provider = _clean(provider)
        statement = select(RetrievalBudget).where(
            RetrievalBudget.configuration_id == configuration_id,
            RetrievalBudget.provider == provider,
        )
        if for_update:
            statement = statement.with_for_update()
        budget = await self.session.scalar(statement)
        if budget is None:
            raise BudgetNotConfigured(
                "No retrieval budget is configured for provider '%s'" % provider
            )
        return budget

    @staticmethod
    def _validate_amount(amount: float) -> float:
        amount = _finite_number(amount, "amount")
        if amount < 0:
            raise GovernanceError("Budget spend cannot be negative")
        return amount

    @staticmethod
    def _status(budget: RetrievalBudget, current_period: str) -> BudgetStatus:
        current_usage = BudgetService._effective_usage(budget, current_period)
        remaining = max(0.0, budget.monthly_limit - current_usage)
        if budget.monthly_limit > 0:
            usage_percent = current_usage / budget.monthly_limit * 100
        else:
            usage_percent = 100.0 if current_usage > 0 else 0.0
        return BudgetStatus(
            provider=budget.provider,
            monthly_limit=round(budget.monthly_limit, 4),
            current_usage=round(current_usage, 4),
            remaining=round(remaining, 4),
            usage_percent=round(usage_percent, 2),
            allocation_percent=round(budget.allocation_percent, 2),
        )

    @staticmethod
    def _effective_usage(budget: RetrievalBudget, current_period: str) -> float:
        if budget.usage_period and budget.usage_period != current_period:
            return 0.0
        return float(budget.current_usage)

    @staticmethod
    def _current_period() -> str:
        return utc_now().strftime("%Y-%m")


def calculate_coverage_gaps(
    regions: Sequence[RegionPriority],
    industries: Sequence[IndustryPriority],
    events: Sequence[EventRecord],
) -> List[CoverageGap]:
    """Compare configured targets with exact, case-insensitive event tag shares.

    An event may contribute one match to multiple enabled priorities. Actual
    percentages use matched assignments as the denominator within each
    dimension, which makes multi-label events explicit and deterministic.

    未配置标签不进入目标分母；一个事件可以同时对多个精确匹配目标贡献覆盖。
    """

    results: List[CoverageGap] = []
    dimensions: Sequence[Tuple[str, Sequence[Any], str, Tuple[str, ...]]] = (
        ("region", regions, "region", ("countries", "continents")),
        ("industry", industries, "industry", ("industries",)),
    )
    for dimension, priorities, name_attribute, event_attributes in dimensions:
        enabled = [item for item in priorities if item.enabled]
        enabled.sort(key=lambda item: _key(getattr(item, name_attribute)))
        counts = {_key(getattr(item, name_attribute)): 0 for item in enabled}
        for event in events:
            tags = {
                _key(value)
                for attribute in event_attributes
                for value in (getattr(event, attribute, None) or [])
                if _clean(str(value))
            }
            for priority_key in counts:
                if priority_key in tags:
                    counts[priority_key] += 1
        total_assignments = sum(counts.values())

        for priority in enabled:
            name = _clean(str(getattr(priority, name_attribute)))
            target = float(priority.weight)
            actual = (
                counts[_key(name)] / total_assignments * 100
                if total_assignments
                else 0.0
            )
            gap = target - actual
            results.append(
                CoverageGap(
                    dimension=dimension,
                    name=name,
                    target_percent=round(target, 2),
                    actual_percent=round(actual, 2),
                    gap_percent=round(gap, 2),
                    recommendation=_coverage_recommendation(
                        dimension, name, gap, total_assignments
                    ),
                )
            )

    dimension_order = {"region": 0, "industry": 1}
    results.sort(
        key=lambda item: (
            dimension_order.get(item.dimension, 99),
            -item.gap_percent,
            item.name.casefold(),
        )
    )
    return results


def _coverage_recommendation(
    dimension: str, name: str, gap: float, total_assignments: int
) -> str:
    if not total_assignments:
        return (
            "No matching event assignments were observed; collect a baseline before "
            "changing the %s target for %s." % (dimension, name)
        )
    if gap > 0.01:
        return (
            "Increase evidence collection for %s %s by approximately %.2f percentage "
            "points, subject to budget approval." % (dimension, name, gap)
        )
    if gap < -0.01:
        return (
            "%s %s is %.2f percentage points above target; consider rebalancing new "
            "retrievals toward under-covered areas." % (dimension.capitalize(), name, -gap)
        )
    return "%s %s is aligned with its configured target." % (
        dimension.capitalize(),
        name,
    )


class CoverageService:
    """Load bounded event samples and compare them with configured targets."""

    def __init__(self, session: AsyncSession, configurations: ConfigurationService) -> None:
        self.session = session
        self.configurations = configurations

    async def gaps(
        self,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
        event_limit: int = MAX_EVENT_SAMPLE,
    ) -> List[CoverageGap]:
        event_limit = _bounded_limit(event_limit, MAX_EVENT_SAMPLE, "event_limit")
        regions, industries = await self.configurations.priorities(configuration_id)
        events = list(
            (
                await self.session.scalars(
                    select(EventRecord)
                    .order_by(EventRecord.created_at.desc(), EventRecord.id.desc())
                    .limit(event_limit)
                )
            ).all()
        )
        return calculate_coverage_gaps(regions, industries, events)


class AgentService:
    """Persistence and state transitions for agent contexts and decisions.

    审批状态只允许从 pending 转向 approved/rejected，不得重复审批。
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def statuses(self) -> List[AgentStatus]:
        """Derive control-center state from the latest persisted agent activity."""

        known_agents = [
            "queue_agent",
            "discovery_agent",
            "source_quality_agent",
            "review_agent",
            "deep_dive_agent",
        ]
        contexts = await self.list_contexts(limit=250)
        latest = {}
        for context in contexts:
            latest.setdefault(context.agent, context)
        latest_completed_wave = next(
            (
                context
                for context in contexts
                if context.agent == "queue_agent"
                and context.outcome == "wave_complete"
            ),
            None,
        )
        statuses = []
        for agent in known_agents:
            context = latest.get(agent)
            if context is None:
                statuses.append(
                    AgentStatus(
                        agent=agent,
                        status="waiting",
                        current_task="No live search activity recorded yet",
                    )
                )
                continue
            if (
                agent != "queue_agent"
                and latest_completed_wave is not None
                and context.created_at <= latest_completed_wave.created_at
            ):
                completed_countries = (latest_completed_wave.payload or {}).get(
                    "countries", []
                )
                completed_count = sum(
                    1
                    for item in completed_countries
                    if isinstance(item, dict) and item.get("phase") == "completed"
                )
                statuses.append(
                    AgentStatus(
                        agent=agent,
                        status="ready",
                        current_task=(
                            "Last country wave complete: %d/%d countries · waiting for "
                            "the next assignment"
                            % (completed_count, len(completed_countries))
                        ),
                    )
                )
                continue
            payload = context.payload or {}
            statuses.append(
                AgentStatus(
                    agent=agent,
                    status=str(payload.get("status") or "ready"),
                    current_task=str(payload.get("currentTask") or context.summary),
                )
            )
        return statuses

    async def save_context(
        self,
        agent: str,
        context_type: str,
        summary: str,
        payload: Optional[Dict[str, Any]] = None,
        outcome: Optional[str] = None,
    ) -> AgentContext:
        agent = _clean(agent)
        context_type = _clean(context_type)
        summary = _clean(summary)
        if not agent or not context_type or not summary:
            raise GovernanceError("Agent, context type, and summary are required")
        context = AgentContext(
            agent=agent,
            context_type=context_type,
            summary=summary,
            outcome=outcome.strip() if outcome else None,
            payload=dict(payload or {}),
        )
        try:
            self.session.add(context)
            await self.session.commit()
            await self.session.refresh(context)
            return context
        except Exception:
            await self.session.rollback()
            raise

    async def list_contexts(
        self, agent: Optional[str] = None, limit: int = 100
    ) -> List[AgentContext]:
        limit = _bounded_limit(limit, MAX_CONTEXT_PAGE)
        statement = select(AgentContext)
        if agent:
            statement = statement.where(AgentContext.agent == _clean(agent))
        statement = statement.order_by(
            AgentContext.created_at.desc(), AgentContext.id.desc()
        ).limit(limit)
        return list((await self.session.scalars(statement)).all())

    async def create_decision(
        self,
        agent: str,
        decision: str,
        reason: str,
        input_context: Dict[str, Any],
        expected_impact: str,
        actions: Sequence[Dict[str, Any]],
        cost_impact: float = 0.0,
        approval_status: str = "pending",
    ) -> AgentDecision:
        approval_status = _key(approval_status)
        if approval_status not in APPROVAL_STATES:
            raise GovernanceError(
                "approval_status must be pending, approved, rejected, or auto-approved"
            )
        cost_impact = _finite_number(cost_impact, "cost_impact")
        if cost_impact < 0:
            raise GovernanceError("cost_impact cannot be negative")
        record = AgentDecision(
            agent=_clean(agent),
            decision=_clean(decision),
            reason=_clean(reason),
            input_context=dict(input_context),
            expected_impact=_clean(expected_impact),
            cost_impact=cost_impact,
            approval_status=approval_status,
            actions=[dict(action) for action in actions[:10]],
        )
        if not all(
            (record.agent, record.decision, record.reason, record.expected_impact)
        ):
            raise GovernanceError(
                "Agent, decision, reason, and expected impact are required"
            )
        try:
            self.session.add(record)
            await self.session.commit()
            await self.session.refresh(record)
            return record
        except Exception:
            await self.session.rollback()
            raise

    async def list_decisions(
        self, approval_status: Optional[str] = None, limit: int = 100
    ) -> List[AgentDecision]:
        limit = _bounded_limit(limit, MAX_DECISION_PAGE)
        statement = select(AgentDecision)
        if approval_status:
            normalized = _key(approval_status)
            if normalized not in APPROVAL_STATES:
                raise GovernanceError(
                    "approval_status must be pending, approved, rejected, or auto-approved"
                )
            statement = statement.where(
                AgentDecision.approval_status == normalized
            )
        statement = statement.order_by(
            AgentDecision.timestamp.desc(), AgentDecision.id.desc()
        ).limit(limit)
        return list((await self.session.scalars(statement)).all())

    async def approve(
        self, decision_id: str, reviewed_by: str = "human_operator"
    ) -> AgentDecision:
        return await self._transition(decision_id, "approved", reviewed_by)

    async def reject(
        self, decision_id: str, reviewed_by: str = "human_operator"
    ) -> AgentDecision:
        return await self._transition(decision_id, "rejected", reviewed_by)

    async def _transition(
        self, decision_id: str, target: str, reviewed_by: str
    ) -> AgentDecision:
        record = await self.session.get(AgentDecision, decision_id)
        if record is None:
            raise DecisionNotFound("Decision '%s' was not found" % decision_id)
        if record.approval_status == target:
            return record
        if record.approval_status != "pending":
            raise DecisionStateConflict(
                "Decision '%s' is already %s and cannot become %s"
                % (decision_id, record.approval_status, target)
            )
        reviewed_by = _clean(reviewed_by) or "human_operator"
        review_time = utc_now()
        context = dict(record.input_context or {})
        context["approval"] = {
            "status": target,
            "reviewed_by": reviewed_by,
            "reviewed_at": review_time.isoformat(),
        }
        result = await self.session.execute(
            update(AgentDecision)
            .where(
                AgentDecision.id == decision_id,
                AgentDecision.approval_status == "pending",
            )
            .values(approval_status=target, input_context=context)
            .returning(AgentDecision.id)
        )
        if result.scalar_one_or_none() is None:
            await self.session.rollback()
            current = await self.session.get(AgentDecision, decision_id)
            if current is None:
                raise DecisionNotFound("Decision '%s' was not found" % decision_id)
            if current.approval_status == target:
                return current
            raise DecisionStateConflict(
                "Decision '%s' changed concurrently to %s and cannot become %s"
                % (decision_id, current.approval_status, target)
            )
        self.session.add(
            AgentContext(
                agent=reviewed_by,
                context_type="decision_review",
                summary="Decision %s was %s" % (decision_id, target),
                outcome=target,
                payload={"decision_id": decision_id, "status": target},
            )
        )
        try:
            await self.session.commit()
            await self.session.refresh(record)
            return record
        except Exception:
            await self.session.rollback()
            raise


class SupervisorService:
    """Create explainable, approval-gated allocation recommendations.

    超级代理只生成带证据的调整提案；是否自动批准由显式配置决定。
    """

    def __init__(
        self,
        configurations: ConfigurationService,
        budgets: BudgetService,
        coverage: CoverageService,
        agents: AgentService,
    ) -> None:
        self.configurations = configurations
        self.budgets = budgets
        self.coverage = coverage
        self.agents = agents

    async def evaluate(
        self, configuration_id: str = DEFAULT_CONFIGURATION_ID
    ) -> SupervisorEvaluation:
        configuration = await self.configurations.get(configuration_id)
        gaps = await self.coverage.gaps(configuration_id)
        budget_status = await self.budgets.statuses(configuration_id)
        positive_gaps = sorted(
            (gap for gap in gaps if gap.gap_percent > 0.01),
            key=lambda item: (-item.gap_percent, item.dimension, item.name.casefold()),
        )
        usable_budgets = sorted(
            (item for item in budget_status if item.remaining > 0),
            key=lambda item: (-item.remaining, item.provider.casefold()),
        )

        actions: List[Dict[str, Any]] = []
        cost_impact = 0.0
        if positive_gaps:
            top_gap = positive_gaps[0]
            selected_budget = usable_budgets[0] if usable_budgets else None
            if selected_budget is not None:
                cost_impact = round(
                    min(
                        selected_budget.remaining,
                        max(1.0, selected_budget.monthly_limit * 0.02),
                    ),
                    2,
                )
            actions.append(
                {
                    "agent": "search_strategy_agent",
                    "action": "propose_coverage_expansion",
                    "parameters": {
                        "dimension": top_gap.dimension,
                        "name": top_gap.name,
                        "target_percent": top_gap.target_percent,
                        "actual_percent": top_gap.actual_percent,
                        "gap_percent": top_gap.gap_percent,
                        "provider": (
                            selected_budget.provider if selected_budget else None
                        ),
                        "max_additional_spend": cost_impact,
                    },
                }
            )
            decision_text = "Prioritize coverage expansion for %s %s" % (
                top_gap.dimension,
                top_gap.name,
            )
            reason = (
                "%s is %.2f percentage points below its %.2f%% target. %s"
                % (
                    top_gap.name,
                    top_gap.gap_percent,
                    top_gap.target_percent,
                    (
                        "Provider %s has %.2f remaining."
                        % (selected_budget.provider, selected_budget.remaining)
                        if selected_budget
                        else (
                            "No provider has remaining budget, so the proposal has a "
                            "zero spend cap."
                        )
                    ),
                )
            )
            expected_impact = (
                "Move observed %s coverage toward its configured target without "
                "exceeding the selected provider budget." % top_gap.name
            )
        else:
            decision_text = "Maintain the current intelligence allocation"
            reason = (
                "No positive target-versus-actual coverage gap was found in the "
                "bounded event sample."
            )
            expected_impact = "Preserve current coverage and spend levels."

        automatic = bool(configuration.supervisor_auto_approve)
        decision = await self.agents.create_decision(
            agent="supervisor",
            decision=decision_text,
            reason=reason,
            input_context={
                "configuration_id": configuration_id,
                "approval_mode": "automatic" if automatic else "human",
                "coverage_method": "exact_case_insensitive_tag_assignment_share",
                "coverage_gaps": [
                    item.model_dump() for item in positive_gaps[:10]
                ],
                "budget_status": [item.model_dump() for item in budget_status[:30]],
            },
            expected_impact=expected_impact,
            cost_impact=cost_impact,
            approval_status="approved" if automatic else "pending",
            actions=actions,
        )
        await self.agents.save_context(
            agent="supervisor",
            context_type="governance_evaluation",
            summary=reason,
            outcome="decision:%s:%s" % (decision.id, decision.approval_status),
            payload={
                "configuration_id": configuration_id,
                "decision_id": decision.id,
                "positive_gap_count": len(positive_gaps),
                "selected_action_count": len(actions),
                "estimated_cost": cost_impact,
            },
        )
        return SupervisorEvaluation(
            decision=AgentDecisionRead.model_validate(decision),
            coverage_gaps=gaps,
            budget_status=budget_status,
        )


class ExpansionService:
    """Build bounded search suggestions from events spanning multiple dimensions.

    只重组事件中已观测的标签，不虚构新地区、行业或组织。
    """

    DIMENSION_FIELDS: Sequence[Tuple[str, Tuple[str, ...]]] = (
        ("geography", ("countries", "continents")),
        ("industry", ("industries",)),
        ("event type", ("event_types",)),
        ("organization", ("organizations",)),
        ("action", ("actions",)),
    )

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def recommendations(
        self, event_limit: int = 500, limit: int = 100
    ) -> List[ExpansionRecommendation]:
        event_limit = _bounded_limit(event_limit, MAX_EVENT_SAMPLE, "event_limit")
        limit = _bounded_limit(limit, MAX_RECOMMENDATIONS)
        events = list(
            (
                await self.session.scalars(
                    select(EventRecord)
                    .order_by(EventRecord.created_at.desc(), EventRecord.id.desc())
                    .limit(event_limit)
                )
            ).all()
        )
        recommendations: List[ExpansionRecommendation] = []
        for event in events:
            recommendation = self.for_event(event)
            if recommendation is not None:
                recommendations.append(recommendation)
            if len(recommendations) >= limit:
                break
        return recommendations

    @classmethod
    def for_event(
        cls, event: EventRecord
    ) -> Optional[ExpansionRecommendation]:
        dimensions: List[Tuple[str, List[str]]] = []
        for label, attributes in cls.DIMENSION_FIELDS:
            values = _unique_strings(
                value
                for attribute in attributes
                for value in (getattr(event, attribute, None) or [])
            )
            if values:
                dimensions.append((label, values))
        if len(dimensions) < 2:
            return None

        queries: List[str] = []
        for left, right in combinations(dimensions, 2):
            left_label, left_values = left
            right_label, right_values = right
            query = "%s %s %s %s market intelligence" % (
                left_values[0],
                right_values[0],
                left_label,
                right_label,
            )
            queries.extend(_unique_strings([query]))
            if len(queries) >= 5:
                break

        related_areas = _unique_strings(
            value for _, values in dimensions for value in values
        )[:12]
        labels = ", ".join(label for label, _ in dimensions)
        return ExpansionRecommendation(
            source_event_id=event.id,
            related_areas=related_areas,
            recommended_queries=queries,
            reason=(
                "Event '%s' links %d dimensions (%s); the queries pair those "
                "observed signals without inventing new facts."
                % (event.title, len(dimensions), labels)
            ),
        )


class CommandInterpreter:
    """Translate bounded operator commands into persisted proposals only.

    命令解析不更改配置；它只输出可审批的结构化 action 和显式假设。
    """

    CHANGE_WORDS = re.compile(
        r"\b(set|change|allocate|increase|raise|boost|prioriti[sz]e|focus|"
        r"decrease|reduce|lower|deprioriti[sz]e|enable|activate|disable|"
        r"deactivate|pause|stop)\b",
        re.IGNORECASE,
    )
    INCREASE_WORDS = re.compile(
        r"\b(increase|raise|boost|prioriti[sz]e|focus)\b", re.IGNORECASE
    )
    DECREASE_WORDS = re.compile(
        r"\b(decrease|reduce|lower|deprioriti[sz]e)\b", re.IGNORECASE
    )
    ENABLE_WORDS = re.compile(r"\b(enable|activate)\b", re.IGNORECASE)
    DISABLE_WORDS = re.compile(
        r"\b(disable|deactivate|pause|stop)\b", re.IGNORECASE
    )
    PERCENT = re.compile(r"(?<!\d)(100(?:\.0+)?|\d{1,2}(?:\.\d+)?)\s*%")

    def __init__(
        self,
        configurations: ConfigurationService,
        agents: AgentService,
    ) -> None:
        self.configurations = configurations
        self.agents = agents

    async def interpret(
        self,
        message: str,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
    ) -> AgentCommandResponse:
        message = _clean(message)
        if len(message) < 2 or len(message) > 2_000:
            raise GovernanceError("Command messages must contain 2 to 2,000 characters")
        configuration = await self.configurations.get(configuration_id)
        has_change_intent = bool(self.CHANGE_WORDS.search(message))
        if not has_change_intent:
            if re.search(r"\b(coverage|gap|under.?covered)\b", message, re.I):
                response = (
                    "This is an information request. Use the coverage-gaps result to "
                    "review target-versus-actual coverage; no change was proposed."
                )
            elif re.search(r"\b(budget|spend|usage|remaining)\b", message, re.I):
                response = (
                    "This is an information request. Review budget status before "
                    "requesting a provider allocation change; no change was proposed."
                )
            else:
                response = (
                    "I didn’t prepare a change because the target and action were not clear. "
                    "You can ask about coverage, budget usage or pending decisions, or name "
                    "a configured region or industry and request increase, decrease, enable "
                    "or disable."
                )
            return AgentCommandResponse(
                response=response,
                proposed_decision=None,
                requires_approval=False,
            )

        targets = self._matched_targets(message, configuration)[:5]

        percent_match = self.PERCENT.search(message)
        requested_weight = (
            float(percent_match.group(1)) if percent_match is not None else None
        )
        actions: List[Dict[str, Any]] = []
        assumptions: List[str] = []
        for dimension, name, current_weight, enabled in targets:
            parameters: Dict[str, Any] = {
                "configuration_id": configuration_id,
                "dimension": dimension,
                "name": name,
                "current_weight": current_weight,
                "current_enabled": enabled,
            }
            if requested_weight is not None:
                action = "set_priority_weight"
                parameters["proposed_weight"] = requested_weight
            elif self.INCREASE_WORDS.search(message):
                action = "set_priority_weight"
                parameters["proposed_weight"] = min(100.0, current_weight + 10.0)
                assumptions.append(
                    "increase means a 10 percentage-point proposal for %s" % name
                )
            elif self.DECREASE_WORDS.search(message):
                action = "set_priority_weight"
                parameters["proposed_weight"] = max(0.0, current_weight - 10.0)
                assumptions.append(
                    "decrease means a 10 percentage-point proposal for %s" % name
                )
            elif self.ENABLE_WORDS.search(message):
                action = "set_priority_enabled"
                parameters["proposed_enabled"] = True
            elif self.DISABLE_WORDS.search(message):
                action = "set_priority_enabled"
                parameters["proposed_enabled"] = False
            else:
                action = "review_priority_change"
            actions.append(
                {
                    "agent": "configuration_agent",
                    "action": action,
                    "parameters": parameters,
                }
            )

        if not actions:
            actions.append(
                {
                    "agent": "configuration_agent",
                    "action": "review_configuration_change",
                    "parameters": {
                        "configuration_id": configuration_id,
                        "operator_message": message,
                    },
                }
            )
            assumptions.append(
                "no configured priority name matched, so manual target review is required"
            )

        reason = "Parsed an explicit change request into %d bounded proposal(s)." % len(
            actions
        )
        if assumptions:
            reason += " Assumptions: %s." % "; ".join(assumptions)
        reason += " No configuration priority was changed."
        decision = await self.agents.create_decision(
            agent="command_interpreter",
            decision="Propose configuration changes from operator command",
            reason=reason,
            input_context={
                "configuration_id": configuration_id,
                "operator_message": message,
                "matched_targets": [
                    {"dimension": dimension, "name": name}
                    for dimension, name, _, _ in targets
                ],
                "assumptions": assumptions,
            },
            expected_impact=(
                "If separately approved and applied, adjust only the identified "
                "configuration fields while preserving governance validation."
            ),
            cost_impact=0.0,
            approval_status="pending",
            actions=actions,
        )
        await self.agents.save_context(
            agent="command_interpreter",
            context_type="operator_command",
            summary="Parsed operator command into an approval-gated proposal",
            outcome="proposed_decision:%s" % decision.id,
            payload={
                "message": message,
                "decision_id": decision.id,
                "actions": actions,
            },
        )
        return AgentCommandResponse(
            response=(
                "I prepared %d proposed change(s). The configuration remains unchanged "
                "until an approved action is explicitly applied." % len(actions)
            ),
            proposed_decision=AgentDecisionRead.model_validate(decision),
            requires_approval=True,
        )

    @staticmethod
    def _matched_targets(
        message: str, configuration: IntelligenceConfigurationRead
    ) -> List[Tuple[str, str, float, bool]]:
        candidates: List[Tuple[int, int, str, str, float, bool]] = []
        configured = [
            ("region", item.region, item.weight, item.enabled)
            for item in configuration.regions
        ] + [
            ("industry", item.industry, item.weight, item.enabled)
            for item in configuration.industries
        ]
        for dimension, name, weight, enabled in configured:
            escaped = re.escape(_clean(name)).replace(r"\ ", r"\s+")
            pattern = re.compile(r"(?<!\w)%s(?!\w)" % escaped, re.IGNORECASE)
            for match in pattern.finditer(message):
                candidates.append(
                    (
                        match.start(),
                        match.end(),
                        dimension,
                        name,
                        weight,
                        enabled,
                    )
                )

        candidates.sort(
            key=lambda item: (item[0], -(item[1] - item[0]), item[2], item[3].casefold())
        )
        selected: List[Tuple[int, int, str, str, float, bool]] = []
        selected_names = set()
        for candidate in candidates:
            start, end, dimension, name, _, _ = candidate
            name_key = (dimension, name.casefold())
            if name_key in selected_names:
                continue
            if any(
                start < chosen_end and end > chosen_start
                for chosen_start, chosen_end, *_ in selected
            ):
                continue
            selected.append(candidate)
            selected_names.add(name_key)
        return [
            (dimension, name, weight, enabled)
            for _, _, dimension, name, weight, enabled in selected
        ]


class GovernanceService:
    """Route-oriented facade for the governance backend.

    API 路由仅依赖此门面，内部再将工作分配给配置、预算、覆盖、代理与命令服务。
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.configurations = ConfigurationService(session)
        self.budgets = BudgetService(session)
        self.coverage = CoverageService(session, self.configurations)
        self.agents = AgentService(session)
        self.supervisor = SupervisorService(
            self.configurations, self.budgets, self.coverage, self.agents
        )
        self.expansion = ExpansionService(session)
        self.commands = CommandInterpreter(self.configurations, self.agents)

    async def get_configuration(
        self,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
        seed_if_missing: bool = True,
    ) -> IntelligenceConfigurationRead:
        try:
            return await self.configurations.get(configuration_id)
        except ConfigurationNotFound:
            if not seed_if_missing:
                raise
            return await self.configurations.seed_defaults(configuration_id)

    async def put_configuration(
        self,
        payload: IntelligenceConfigurationWrite,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
    ) -> IntelligenceConfigurationRead:
        return await self.configurations.upsert(payload, configuration_id)

    async def create_configuration(
        self,
        payload: IntelligenceConfigurationWrite,
        configuration_id: str,
    ) -> IntelligenceConfigurationRead:
        return await self.configurations.create(payload, configuration_id)

    async def update_configuration(
        self,
        payload: IntelligenceConfigurationWrite,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
    ) -> IntelligenceConfigurationRead:
        return await self.configurations.update(payload, configuration_id)

    async def list_configurations(
        self, limit: int = 100
    ) -> List[IntelligenceConfigurationRead]:
        return await self.configurations.list(limit)

    async def delete_configuration(
        self, configuration_id: str = DEFAULT_CONFIGURATION_ID
    ) -> None:
        await self.configurations.delete(configuration_id)

    async def get_agent_statuses(self) -> List[AgentStatus]:
        return await self.agents.statuses()

    async def save_agent_context(
        self,
        agent: str,
        context_type: str,
        summary: str,
        payload: Optional[Dict[str, Any]] = None,
        outcome: Optional[str] = None,
    ) -> AgentContext:
        return await self.agents.save_context(
            agent, context_type, summary, payload, outcome
        )

    async def record_agent_decision(
        self,
        agent: str,
        decision: str,
        reason: str,
        input_context: Dict[str, Any],
        expected_impact: str,
        actions: Sequence[Dict[str, Any]],
        approval_status: str = "auto-approved",
    ) -> AgentDecision:
        return await self.agents.create_decision(
            agent,
            decision,
            reason,
            input_context,
            expected_impact,
            actions,
            approval_status=approval_status,
        )

    async def list_agent_contexts(
        self, agent: Optional[str] = None, limit: int = 100
    ) -> List[AgentContext]:
        return await self.agents.list_contexts(agent, limit)

    async def interpret_command(
        self,
        message: str,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
    ) -> AgentCommandResponse:
        await self.get_configuration(configuration_id, seed_if_missing=True)
        cleaned = _clean(message)
        normalized = cleaned.casefold()

        if re.fullmatch(
            r"(?:hi|hello|hey|good (?:morning|afternoon|evening))[!. ]*",
            normalized,
        ):
            return AgentCommandResponse(
                response=(
                    "Hi — I’m ready. I can summarize coverage gaps, explain the latest "
                    "pending decision, review budget pressure, or prepare an approval-gated "
                    "strategy change. Try a suggested command below, or ask a question in "
                    "your own words."
                ),
                proposed_decision=None,
                requires_approval=False,
            )

        if re.search(
            r"\b(lower[- ]cost|lower the cost|cheaper|"
            r"reduce (?:api |search |retrieval )?cost|cost[- ]saving)\b",
            normalized,
        ):
            return await self._propose_lower_cost_plan(cleaned, configuration_id)

        if re.search(r"\b(coverage|gap|under.?covered)\b", normalized):
            gaps = await self.coverage.gaps(configuration_id)
            if not gaps:
                response = (
                    "Coverage is currently aligned with the configured targets. "
                    "No governed change is needed based on the latest event sample."
                )
            else:
                ranked = sorted(
                    gaps, key=lambda item: item.gap_percent, reverse=True
                )[:3]
                lines = [
                    "%s %s: %.0f-point gap (%.0f%% actual vs %.0f%% target). %s"
                    % (
                        item.dimension.capitalize(),
                        item.name,
                        item.gap_percent,
                        item.actual_percent,
                        item.target_percent,
                        item.recommendation,
                    )
                    for item in ranked
                ]
                response = "The highest-value coverage gaps are:\n• " + "\n• ".join(lines)
                response += "\n\nThis is a live diagnosis; no configuration was changed."
            return AgentCommandResponse(
                response=response,
                proposed_decision=None,
                requires_approval=False,
            )

        if (
            re.search(r"\b(agents?|workers?)\b", normalized)
            and re.search(r"\b(status|state|doing|working|active|ready)\b", normalized)
        ):
            statuses = await self.agents.statuses()
            lines = [
                "%s — %s: %s" % (item.agent, item.status, item.current_task)
                for item in statuses
            ]
            return AgentCommandResponse(
                response=(
                    "Current functional-agent state:\n• "
                    + "\n• ".join(lines)
                    + "\n\nThis is a live status read; no search or setting was changed."
                ),
                proposed_decision=None,
                requires_approval=False,
            )

        if re.search(r"\b(?:why|explain)\b", normalized) and re.search(
            r"\b(?:deepen|monitor)(?:ed|ing)?\b", normalized
        ):
            decisions = [
                item
                for item in await self.agents.list_decisions(limit=100)
                if item.agent == "review_agent"
            ]
            target_match = re.search(
                r"\b(?:deepen|monitor)(?:ed|ing)?\s+(.+?)"
                r"(?:\s+business(?:-news)?(?:\s+search)?|[?.!]|$)",
                cleaned,
                re.IGNORECASE,
            )
            target = target_match.group(1).strip() if target_match else ""
            decision = next(
                (
                    item
                    for item in decisions
                    if not target or target.casefold() in item.decision.casefold()
                ),
                None,
            )
            if decision is None:
                response = (
                    "I could not find a matching review-agent decision in the latest "
                    "100 records. Name the country as it appears in Decision History."
                )
            else:
                action = (
                    "focused follow-up"
                    if decision.decision.casefold().startswith("deepen")
                    else "baseline monitoring"
                )
                response = (
                    "%s chose %s.\n\nWhy: %s\n\nExpected impact: %s\n\n"
                    "Approval state: %s. No new search was started by this explanation."
                    % (
                        decision.decision,
                        action,
                        decision.reason,
                        decision.expected_impact,
                        decision.approval_status,
                    )
                )
            return AgentCommandResponse(
                response=response,
                proposed_decision=None,
                requires_approval=False,
            )

        if re.search(
            r"\b(?:explain|show|what is|what's).*"
            r"\b(?:pending|latest).*\bdecision\b",
            normalized,
        ) or re.search(r"\b(?:latest|pending) decision\b", normalized):
            pending = await self.agents.list_decisions("pending", limit=1)
            if not pending:
                response = (
                    "The approval queue is clear. There is no pending decision to explain."
                )
            else:
                decision = pending[0]
                response = (
                    "Latest pending decision: %s\n\nWhy it was proposed: %s\n\n"
                    "Expected impact: %s\n\nNothing has been applied; it still "
                    "requires human approval."
                    % (decision.decision, decision.reason, decision.expected_impact)
                )
            return AgentCommandResponse(
                response=response,
                proposed_decision=None,
                requires_approval=False,
            )

        if re.search(
            r"\b(budget|spend|usage|remaining)\b", normalized
        ) and not self.commands.CHANGE_WORDS.search(cleaned):
            statuses = await self.budgets.statuses(configuration_id)
            if not statuses:
                response = (
                    "No retrieval budgets are configured, so there is no live budget "
                    "status to report."
                )
            else:
                lines = [
                    "%s: %.0f%% used, $%.0f remaining"
                    % (item.provider, item.usage_percent, item.remaining)
                    for item in sorted(
                        statuses, key=lambda item: item.usage_percent, reverse=True
                    )
                ]
                response = "Current retrieval budget status:\n• " + "\n• ".join(lines)
                response += "\n\nNo allocation was changed."
            return AgentCommandResponse(
                response=response,
                proposed_decision=None,
                requires_approval=False,
            )
        return await self.commands.interpret(message, configuration_id)

    async def _propose_lower_cost_plan(
        self,
        operator_message: str,
        configuration_id: str,
    ) -> AgentCommandResponse:
        """Prepare a concrete, non-executing weekly retrieval plan from live state."""

        budgets = await self.budgets.statuses(configuration_id)
        gaps = await self.coverage.gaps(configuration_id)
        highest_usage = max(budgets, key=lambda item: item.usage_percent, default=None)
        priority_gaps = sorted(
            gaps, key=lambda item: item.gap_percent, reverse=True
        )[:3]
        protected_targets = [
            "%s: %s" % (item.dimension, item.name) for item in priority_gaps
        ]
        budget_summary = [
            {
                "provider": item.provider,
                "usage_percent": item.usage_percent,
                "remaining": item.remaining,
            }
            for item in budgets
        ]
        actions = [
            {
                "agent": "queue_agent",
                "action": "deduplicate_planned_queries",
                "parameters": {
                    "configuration_id": configuration_id,
                    "window": "this_week",
                    "preserve_targets": protected_targets,
                },
            },
            {
                "agent": "discovery_agent",
                "action": "reuse_qualified_sources_before_discovery",
                "parameters": {
                    "configuration_id": configuration_id,
                    "window": "this_week",
                },
            },
            {
                "agent": "budget_guardian",
                "action": "review_low_value_recurring_runs",
                "parameters": {
                    "configuration_id": configuration_id,
                    "window": "this_week",
                    "maximum_country_concurrency": 3,
                },
            },
        ]
        pressure = (
            "%s is the most-used configured provider at %.0f%%. "
            % (highest_usage.provider, highest_usage.usage_percent)
            if highest_usage is not None
            else "No provider budget usage is available. "
        )
        reason = (
            pressure
            + "The proposal removes duplicate queries and reuses qualified sources before "
            "reducing coverage. High-gap targets remain protected. No numeric savings are "
            "claimed until per-query costs are measured."
        )
        expected = (
            "Reduce avoidable search calls this week while preserving work on %s. Approval "
            "records the plan for agents; it does not silently change configuration or "
            "run searches."
            % (
                ", ".join(protected_targets)
                if protected_targets
                else "configured priority areas"
            )
        )
        decision = await self.agents.create_decision(
            agent="strategy_supervisor",
            decision="Adopt a lower-cost retrieval plan for this week",
            reason=reason,
            input_context={
                "configuration_id": configuration_id,
                "operator_message": operator_message,
                "budget_status": budget_summary,
                "protected_targets": protected_targets,
                "assumption": "Savings require validation from actual per-run costs.",
            },
            expected_impact=expected,
            cost_impact=0.0,
            approval_status="pending",
            actions=actions,
        )
        await self.agents.save_context(
            agent="strategy_supervisor",
            context_type="operator_command",
            summary="Prepared an approval-gated lower-cost weekly retrieval plan",
            outcome="proposed_decision:%s" % decision.id,
            payload={"message": operator_message, "decision_id": decision.id},
        )
        return AgentCommandResponse(
            response=(
                "I prepared a three-part weekly plan: deduplicate planned queries, reuse "
                "qualified sources before new discovery, and review low-value recurring runs. "
                "Priority coverage gaps stay protected. Review the evidence and actions below; "
                "nothing has been applied yet."
            ),
            proposed_decision=AgentDecisionRead.model_validate(decision),
            requires_approval=True,
        )

    async def get_coverage_gaps(
        self,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
        event_limit: int = MAX_EVENT_SAMPLE,
    ) -> List[CoverageGap]:
        await self.get_configuration(configuration_id, seed_if_missing=True)
        return await self.coverage.gaps(configuration_id, event_limit)

    async def get_recommendations(
        self, event_limit: int = 500, limit: int = 100
    ) -> List[ExpansionRecommendation]:
        return await self.expansion.recommendations(event_limit, limit)

    async def list_decisions(
        self, approval_status: Optional[str] = None, limit: int = 100
    ) -> List[AgentDecision]:
        return await self.agents.list_decisions(approval_status, limit)

    async def approve_decision(
        self, decision_id: str, reviewed_by: str = "human_operator"
    ) -> AgentDecision:
        return await self.agents.approve(decision_id, reviewed_by)

    async def reject_decision(
        self, decision_id: str, reviewed_by: str = "human_operator"
    ) -> AgentDecision:
        return await self.agents.reject(decision_id, reviewed_by)

    async def evaluate_supervisor(
        self, configuration_id: str = DEFAULT_CONFIGURATION_ID
    ) -> SupervisorEvaluation:
        await self.get_configuration(configuration_id, seed_if_missing=True)
        return await self.supervisor.evaluate(configuration_id)

    async def get_budget_status(
        self, configuration_id: str = DEFAULT_CONFIGURATION_ID
    ) -> List[BudgetStatus]:
        return await self.budgets.statuses(configuration_id)

    async def ensure_budget_available(
        self,
        provider: str,
        amount: float,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
    ) -> RetrievalBudget:
        return await self.budgets.ensure_available(
            provider, amount, configuration_id
        )

    async def get_budget_ledger(
        self, provider: Optional[str] = None, limit: int = 100
    ) -> List[BudgetLedger]:
        return await self.budgets.list_ledger(provider, limit)

    async def record_budget_usage(
        self,
        provider: str,
        amount: float,
        description: str,
        search_run_id: Optional[str] = None,
        configuration_id: str = DEFAULT_CONFIGURATION_ID,
    ) -> BudgetLedger:
        return await self.budgets.record_spend(
            provider,
            amount,
            description,
            search_run_id,
            configuration_id,
        )


__all__ = [
    "AgentService",
    "BudgetExceeded",
    "BudgetNotConfigured",
    "BudgetService",
    "CommandInterpreter",
    "ConfigurationConflict",
    "ConfigurationNotFound",
    "ConfigurationService",
    "CoverageService",
    "DecisionNotFound",
    "DecisionStateConflict",
    "ExpansionService",
    "GovernanceError",
    "GovernanceService",
    "SupervisorService",
    "WeightValidationError",
    "calculate_coverage_gaps",
    "default_configuration_payload",
    "validate_enabled_weights",
]
