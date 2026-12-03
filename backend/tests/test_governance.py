"""Tests for objectives, budgets, supervisor decisions, and approval safety."""

import asyncio

import pytest
from sqlalchemy import func, select

from app.database import create_database, initialize_database
from app.models import (
    AgentContext,
    AgentDecision,
    BudgetLedger,
    EventRecord,
    IndustryPriority,
    RegionPriority,
    RetrievalBudget,
)
from app.schemas import IndustryPriorityInput, RegionPriorityInput
from app.services.governance import (
    BudgetExceeded,
    ConfigurationNotFound,
    DecisionStateConflict,
    GovernanceService,
    WeightValidationError,
    calculate_coverage_gaps,
    default_configuration_payload,
    validate_enabled_weights,
)


@pytest.fixture
async def session():
    engine, session_factory = create_database("sqlite+aiosqlite:///:memory:")
    await initialize_database(engine)
    async with session_factory() as database_session:
        yield database_session
    await engine.dispose()


def test_enabled_weight_validation_uses_tolerance_and_ignores_disabled_items():
    valid = [
        RegionPriorityInput(region="Asia", weight=60.2),
        RegionPriorityInput(region="Europe", weight=39.4),
        RegionPriorityInput(region="Africa", weight=90, enabled=False),
    ]
    validate_enabled_weights(valid, "region", "region")

    invalid = [
        IndustryPriorityInput(industry="Energy", weight=60),
        IndustryPriorityInput(industry="AI", weight=30),
    ]
    with pytest.raises(WeightValidationError, match="got 90.00"):
        validate_enabled_weights(invalid, "industry", "industry")


async def test_configuration_seed_and_upsert_replace_children(session):
    service = GovernanceService(session)
    seeded = await service.get_configuration()

    assert seeded.id == "default"
    assert sum(item.weight for item in seeded.regions if item.enabled) == 100
    assert sum(item.weight for item in seeded.industries if item.enabled) == 100

    payload = default_configuration_payload()
    payload.objective = "Track a narrower evidence-backed expansion objective."
    payload.regions = [
        RegionPriorityInput(region="Asia", weight=70),
        RegionPriorityInput(region="Europe", weight=30),
    ]
    updated = await service.put_configuration(payload)

    assert updated.objective.startswith("Track a narrower")
    assert [item.region for item in updated.regions] == ["Asia", "Europe"]
    region_count = await session.scalar(select(func.count()).select_from(RegionPriority))
    assert region_count == 2


async def test_configuration_rejects_unbalanced_enabled_weights(session):
    service = GovernanceService(session)
    payload = default_configuration_payload()
    payload.regions = [
        RegionPriorityInput(region="Asia", weight=70),
        RegionPriorityInput(region="Europe", weight=20),
    ]

    with pytest.raises(WeightValidationError):
        await service.put_configuration(payload)

    count = await session.scalar(
        select(func.count()).select_from(RegionPriority)
    )
    assert count == 0


async def test_named_configuration_create_list_update_and_delete(session):
    service = GovernanceService(session)
    payload = default_configuration_payload()
    created = await service.create_configuration(payload, "scenario")
    assert created.id == "scenario"
    assert [item.id for item in await service.list_configurations()] == ["scenario"]

    payload.objective = "Updated scenario objective"
    updated = await service.update_configuration(payload, "scenario")
    assert updated.objective == "Updated scenario objective"

    await service.delete_configuration("scenario")
    with pytest.raises(ConfigurationNotFound):
        await service.get_configuration("scenario", seed_if_missing=False)


async def test_budget_enforcement_writes_ledger_and_preserves_usage_on_rejection(session):
    service = GovernanceService(session)
    await service.get_configuration()

    ledger = await service.record_budget_usage(
        "search_api", 900, "bounded search run", search_run_id="run-1"
    )
    assert ledger.amount == 900

    with pytest.raises(BudgetExceeded) as caught:
        await service.record_budget_usage("search_api", 101, "would exceed limit")
    assert caught.value.remaining == 100

    statuses = await service.budgets.statuses()
    assert statuses[0].current_usage == 900
    assert statuses[0].remaining == 100
    ledger_count = await session.scalar(select(func.count()).select_from(BudgetLedger))
    assert ledger_count == 1


async def test_budget_usage_rolls_over_when_calendar_period_changes(session):
    service = GovernanceService(session)
    await service.get_configuration()
    budget = await session.scalar(
        select(RetrievalBudget).where(RetrievalBudget.provider == "search_api")
    )
    budget.current_usage = budget.monthly_limit
    budget.usage_period = "2000-01"
    await session.commit()

    before_charge = await service.budgets.statuses()
    configuration = await service.get_configuration()
    assert before_charge[0].current_usage == 0
    assert configuration.budgets[0].current_usage == 0
    await service.record_budget_usage("search_api", 1, "first charge this month")
    after_charge = await service.budgets.statuses()

    assert after_charge[0].current_usage == 1
    assert budget.usage_period != "2000-01"


async def test_concurrent_budget_charges_cannot_overrun_limit(tmp_path):
    engine, session_factory = create_database(
        "sqlite+aiosqlite:///%s" % (tmp_path / "budget-race.db")
    )
    await initialize_database(engine)
    async with session_factory() as seed_session:
        await GovernanceService(seed_session).get_configuration()

    async def charge():
        async with session_factory() as charge_session:
            try:
                await GovernanceService(charge_session).record_budget_usage(
                    "search_api", 600, "concurrent bounded charge"
                )
                return "recorded"
            except BudgetExceeded:
                return "rejected"

    outcomes = await asyncio.gather(charge(), charge())
    assert sorted(outcomes) == ["recorded", "rejected"]
    async with session_factory() as verification_session:
        status = await GovernanceService(verification_session).budgets.statuses()
        ledger_count = await verification_session.scalar(
            select(func.count()).select_from(BudgetLedger)
        )
    await engine.dispose()

    assert status[0].current_usage == 600
    assert ledger_count == 1


def test_actual_vs_target_coverage_uses_multilabel_assignment_shares():
    regions = [
        RegionPriority(region="Asia", weight=60, enabled=True),
        RegionPriority(region="Europe", weight=40, enabled=True),
    ]
    industries = [
        IndustryPriority(industry="Energy", weight=70, enabled=True),
        IndustryPriority(industry="AI", weight=30, enabled=True),
    ]
    events = [
        EventRecord(
            title="Asia energy",
            summary="event",
            continents=["Asia"],
            industries=["Energy"],
        ),
        EventRecord(
            title="Asia AI",
            summary="event",
            countries=["Asia"],
            industries=["AI"],
        ),
        EventRecord(
            title="Europe energy",
            summary="event",
            continents=["Europe"],
            industries=["Energy"],
        ),
    ]

    gaps = calculate_coverage_gaps(regions, industries, events)
    by_key = {(item.dimension, item.name): item for item in gaps}
    assert by_key[("region", "Asia")].actual_percent == 66.67
    assert by_key[("region", "Europe")].gap_percent == 6.67
    assert by_key[("industry", "Energy")].actual_percent == 66.67
    assert by_key[("industry", "AI")].gap_percent == -3.33


async def test_supervisor_decision_is_pending_or_automatically_approved(session):
    service = GovernanceService(session)
    await service.get_configuration()

    pending = await service.evaluate_supervisor()
    assert pending.decision.approval_status == "pending"
    assert pending.decision.actions[0]["action"] == "propose_coverage_expansion"
    assert pending.decision.input_context["approval_mode"] == "human"

    payload = default_configuration_payload()
    payload.supervisor_auto_approve = True
    await service.put_configuration(payload)
    automatic = await service.evaluate_supervisor()

    assert automatic.decision.approval_status == "approved"
    assert automatic.decision.input_context["approval_mode"] == "automatic"
    supervisor_contexts = await service.list_agent_contexts(agent="supervisor")
    assert len(supervisor_contexts) == 2
    assert supervisor_contexts[0].context_type == "governance_evaluation"


async def test_decision_approval_and_rejection_are_bounded_state_transitions(session):
    service = GovernanceService(session)
    decision = await service.agents.create_decision(
        agent="test_agent",
        decision="Propose one action",
        reason="A deterministic test reason",
        input_context={},
        expected_impact="No external side effect",
        actions=[],
    )

    approved = await service.approve_decision(decision.id, reviewed_by="reviewer")
    assert approved.approval_status == "approved"
    assert (await service.approve_decision(decision.id)).approval_status == "approved"
    with pytest.raises(DecisionStateConflict):
        await service.reject_decision(decision.id)

    review_context = await session.scalar(
        select(AgentContext).where(AgentContext.context_type == "decision_review")
    )
    assert review_context.payload["decision_id"] == decision.id


async def test_agent_context_round_trip_is_bounded_and_filterable(session):
    service = GovernanceService(session)
    saved = await service.save_agent_context(
        agent="coverage_agent",
        context_type="coverage_snapshot",
        summary="Compared target and actual assignments",
        outcome="two gaps",
        payload={"sample_size": 25},
    )

    contexts = await service.list_agent_contexts(agent="coverage_agent", limit=10)

    assert [item.id for item in contexts] == [saved.id]
    assert contexts[0].payload == {"sample_size": 25}


async def test_completed_wave_resets_stale_worker_statuses(session):
    service = GovernanceService(session)
    await service.save_agent_context(
        agent="discovery_agent",
        context_type="activity",
        summary="Searching Colombia",
        payload={"status": "active", "currentTask": "Searching Colombia"},
    )
    await service.save_agent_context(
        agent="review_agent",
        context_type="activity",
        summary="Reviewing Colombia",
        payload={"status": "review", "currentTask": "Reviewing Colombia"},
    )
    await service.save_agent_context(
        agent="queue_agent",
        context_type="activity",
        summary="Country wave finished",
        outcome="wave_complete",
        payload={
            "status": "ready",
            "currentTask": "Country wave finished: 1/1 completed",
            "countries": [{"country": "Colombia", "phase": "completed"}],
        },
    )

    statuses = {item.agent: item for item in await service.get_agent_statuses()}

    assert statuses["queue_agent"].status == "ready"
    assert statuses["discovery_agent"].status == "ready"
    assert statuses["review_agent"].status == "ready"
    assert "waiting for the next assignment" in statuses["discovery_agent"].current_task


async def test_command_interpreter_proposes_without_mutating_priorities(session):
    service = GovernanceService(session)
    before = await service.get_configuration()
    before_weights = {item.region: item.weight for item in before.regions}

    response = await service.interpret_command("Increase Asia priority")
    after = await service.get_configuration()

    assert response.requires_approval is True
    assert response.proposed_decision.approval_status == "pending"
    assert response.proposed_decision.actions[0]["parameters"]["proposed_weight"] == 40
    assert {item.region: item.weight for item in after.regions} == before_weights
    assert "No configuration priority was changed" in response.proposed_decision.reason

    decisions = await service.list_decisions(approval_status="pending")
    assert [item.id for item in decisions] == [response.proposed_decision.id]


async def test_information_command_does_not_create_a_decision(session):
    service = GovernanceService(session)
    await service.get_configuration()

    response = await service.interpret_command("What are the current coverage gaps?")

    assert response.requires_approval is False
    assert response.proposed_decision is None
    decision_count = await session.scalar(
        select(func.count()).select_from(AgentDecision)
    )
    assert decision_count == 0


async def test_greeting_returns_conversational_help_without_a_decision(session):
    service = GovernanceService(session)

    response = await service.interpret_command("hi")

    assert response.requires_approval is False
    assert response.proposed_decision is None
    assert "I’m ready" in response.response
    assert "No bounded configuration" not in response.response


async def test_lower_cost_command_creates_specific_reviewable_plan(session):
    service = GovernanceService(session)

    response = await service.interpret_command(
        "Propose a lower-cost retrieval plan for this week."
    )

    assert response.requires_approval is True
    assert response.proposed_decision.agent == "strategy_supervisor"
    assert response.proposed_decision.decision == (
        "Adopt a lower-cost retrieval plan for this week"
    )
    assert [action["action"] for action in response.proposed_decision.actions] == [
        "deduplicate_planned_queries",
        "reuse_qualified_sources_before_discovery",
        "review_low_value_recurring_runs",
    ]
    assert "nothing has been applied" in response.response.lower()


async def test_pending_decision_explanation_uses_latest_live_record(session):
    service = GovernanceService(session)
    proposal = await service.interpret_command(
        "Propose a lower-cost retrieval plan for this week."
    )

    response = await service.interpret_command("Explain the latest pending decision.")

    assert response.requires_approval is False
    assert response.proposed_decision is None
    assert proposal.proposed_decision.decision in response.response
    assert "still requires human approval" in response.response


async def test_agent_status_prompt_reads_live_worker_state_without_a_decision(session):
    service = GovernanceService(session)

    response = await service.interpret_command("What are the agents doing now?")

    assert response.requires_approval is False
    assert response.proposed_decision is None
    assert "queue_agent" in response.response
    assert "no search or setting was changed" in response.response.lower()


async def test_review_decision_explanation_can_target_a_country(session):
    service = GovernanceService(session)
    await service.agents.create_decision(
        agent="review_agent",
        decision="Deepen Chile business-news search",
        reason="A current country-matched investment event passed the threshold.",
        input_context={"country": "Chile"},
        expected_impact="Add one bounded follow-up query",
        actions=[{"type": "deep_search", "country": "Chile"}],
        approval_status="auto-approved",
    )

    response = await service.interpret_command("Why did the agent deepen Chile?")

    assert response.requires_approval is False
    assert response.proposed_decision is None
    assert "Deepen Chile business-news search" in response.response
    assert "country-matched investment event" in response.response


async def test_expansion_recommendations_require_multiple_observed_dimensions(session):
    service = GovernanceService(session)
    multi = EventRecord(
        title="Hydrogen contracts expand",
        summary="A cross-border contract event",
        countries=["Germany"],
        continents=["Europe"],
        industries=["Energy"],
        event_types=["Investment"],
        organizations=["Example Energy"],
        actions=["expansion"],
    )
    single = EventRecord(
        title="Geography only",
        summary="Only one observed dimension",
        countries=["Canada"],
    )
    session.add_all([multi, single])
    await session.commit()

    recommendations = await service.get_recommendations()

    assert len(recommendations) == 1
    assert recommendations[0].source_event_id == multi.id
    assert "Germany" in recommendations[0].related_areas
    assert 1 <= len(recommendations[0].recommended_queries) <= 5
    assert all("market intelligence" in query for query in recommendations[0].recommended_queries)
