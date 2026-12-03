"""Tests for query generation and exploration-versus-exploitation allocation."""

import random
from dataclasses import dataclass

import pytest

from app.services.search_strategy import (
    allocate_strategy_slots,
    generate_search_queries,
    select_strategy_mix,
)


@dataclass
class Candidate:
    query: str
    exploration: bool
    value_score: float
    run_count: int = 0
    active: bool = True


def test_default_allocation_is_seven_exploitation_and_three_exploration():
    allocation = allocate_strategy_slots(10)

    assert allocation.exploitation == 7
    assert allocation.exploration == 3


def test_selector_ranks_exploitation_and_uses_seeded_exploration():
    exploitation = [
        Candidate("focused-%d" % index, False, value_score=float(index))
        for index in range(10)
    ]
    exploration = [
        Candidate("broad-%d" % index, True, value_score=0.0)
        for index in range(5)
    ]
    inactive = Candidate("inactive", False, value_score=100, active=False)

    selected = select_strategy_mix(
        [*exploitation, *exploration, inactive],
        limit=10,
        randomizer=random.Random(11),
    )

    assert sum(not item.exploration for item in selected) == 7
    assert sum(item.exploration for item in selected) == 3
    assert {item.query for item in selected if not item.exploration} == {
        "focused-%d" % index for index in range(3, 10)
    }
    assert inactive not in selected


def test_selector_backfills_when_exploration_pool_is_short():
    candidates = [
        Candidate("focused-%d" % index, False, value_score=float(index))
        for index in range(5)
    ]
    candidates.append(Candidate("only-exploration", True, value_score=0))

    selected = select_strategy_mix(candidates, limit=5)

    assert len(selected) == 5
    assert sum(item.exploration for item in selected) == 1


def test_query_generation_deduplicates_dimensions_and_marks_a_70_30_mix():
    generated = generate_search_queries(
        "  battery   supply chain ",
        geographies=["Germany", " germany ", "Poland", "France"],
        industries=["EV", "Energy Storage", " ev ", "Mining"],
        max_queries=10,
    )

    assert len(generated) == 10
    assert sum(not candidate.exploration for candidate in generated) == 7
    assert sum(candidate.exploration for candidate in generated) == 3
    assert len({candidate.query.casefold() for candidate in generated}) == 10
    assert all(candidate.topic == "battery supply chain" for candidate in generated)


@pytest.mark.parametrize("ratio", [-0.01, 1.01])
def test_invalid_exploration_ratio_is_rejected(ratio):
    with pytest.raises(ValueError):
        allocate_strategy_slots(10, ratio)
