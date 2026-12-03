"""Generate and select bounded exploration/exploitation search strategies.

策略层只生成和排序查询，不调用搜索 API，因此可以确定性测试。
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import List, Optional, Protocol, Sequence, Tuple, TypeVar


DEFAULT_EXPLORATION_RATIO = 0.30


class StrategyCandidate(Protocol):
    """Smallest contract needed to schedule an existing search strategy."""

    query: str
    exploration: bool
    active: bool
    value_score: float
    run_count: int


StrategyCandidateT = TypeVar("StrategyCandidateT", bound=StrategyCandidate)


@dataclass(frozen=True)
class StrategyAllocation:
    """Number of proven and exploratory slots in one scheduled batch."""

    exploitation: int
    exploration: int


@dataclass(frozen=True)
class GeneratedSearchQuery:
    """Persistence-neutral query candidate compatible with ``SearchStrategy``."""

    topic: str
    geographies: Tuple[str, ...]
    industries: Tuple[str, ...]
    query: str
    exploration: bool
    active: bool = True
    value_score: float = 0.0
    run_count: int = 0


def allocate_strategy_slots(
    total: int, exploration_ratio: float = DEFAULT_EXPLORATION_RATIO
) -> StrategyAllocation:
    """Return a rounded exploitation/exploration allocation for a batch.

    The default produces seven exploitation and three exploration slots for a
    ten-strategy batch.  Half slots round up so that small non-zero batches can
    still exercise exploration.

    “半格向上取整”保证较小批次也有机会保留探索位。
    """

    if total < 0:
        raise ValueError("total must be non-negative")
    if not 0 <= exploration_ratio <= 1:
        raise ValueError("exploration_ratio must be between 0 and 1")

    exploration = int(total * exploration_ratio + 0.5)
    exploration = min(total, max(0, exploration))
    return StrategyAllocation(
        exploitation=total - exploration,
        exploration=exploration,
    )


def select_strategy_mix(
    candidates: Sequence[StrategyCandidateT],
    limit: int,
    exploration_ratio: float = DEFAULT_EXPLORATION_RATIO,
    randomizer: Optional[random.Random] = None,
) -> List[StrategyCandidateT]:
    """Select active strategies with a 70/30 exploit/explore default.

    Exploitation favors proven value and then less frequently run strategies.
    Exploration favors under-tested strategies unless a seeded ``randomizer``
    is supplied.  A short pool is safely backfilled from the other category.

    任一类别不足时由另一类回填，但绝不超过 ``limit``。
    """

    if limit < 0:
        raise ValueError("limit must be non-negative")
    if not 0 <= exploration_ratio <= 1:
        raise ValueError("exploration_ratio must be between 0 and 1")

    active = [candidate for candidate in candidates if candidate.active]
    target = min(limit, len(active))
    if target == 0:
        return []

    exploitation = sorted(
        (candidate for candidate in active if not candidate.exploration),
        key=lambda candidate: (
            -float(candidate.value_score),
            -float(getattr(candidate, "priority_score", 0.0)),
            int(candidate.run_count),
            candidate.query.casefold(),
        ),
    )
    exploration = sorted(
        (candidate for candidate in active if candidate.exploration),
        key=lambda candidate: (
            int(candidate.run_count),
            -float(getattr(candidate, "priority_score", 0.0)),
            -float(candidate.value_score),
            candidate.query.casefold(),
        ),
    )
    if randomizer is not None:
        randomizer.shuffle(exploration)

    allocation = allocate_strategy_slots(target, exploration_ratio)
    chosen_exploitation = exploitation[: allocation.exploitation]
    chosen_exploration = exploration[: allocation.exploration]
    selected = [*chosen_exploitation, *chosen_exploration]

    # Preserve the requested batch size when one category has too few entries.
    remaining = target - len(selected)
    if remaining:
        leftovers = [
            *exploitation[len(chosen_exploitation) :],
            *exploration[len(chosen_exploration) :],
        ]
        selected.extend(leftovers[:remaining])
    return selected


def generate_search_queries(
    topic: str,
    geographies: Sequence[str] = (),
    industries: Sequence[str] = (),
    max_queries: int = 20,
    exploration_ratio: float = DEFAULT_EXPLORATION_RATIO,
) -> List[GeneratedSearchQuery]:
    """Generate focused and deliberately broader search query candidates.

    Focused cross-products exploit the configured geography and industry.
    Broader single-dimension and discovery-modifier queries provide exploration.
    Duplicate and blank dimensions are removed case-insensitively.

    利用查询交叉地区与行业；探索查询则主动放宽维度以补充覆盖。
    """

    cleaned_topic = _clean_term(topic)
    if not cleaned_topic:
        raise ValueError("topic must not be blank")
    if max_queries <= 0:
        raise ValueError("max_queries must be positive")

    cleaned_geographies = _unique_terms(geographies)
    cleaned_industries = _unique_terms(industries)
    focused: List[GeneratedSearchQuery] = []
    exploratory: List[GeneratedSearchQuery] = []
    seen_queries = set()

    def add(
        target: List[GeneratedSearchQuery],
        query_parts: Sequence[str],
        selected_geographies: Sequence[str],
        selected_industries: Sequence[str],
        exploration: bool,
    ) -> None:
        query = " ".join(part for part in query_parts if part)
        key = query.casefold()
        if key in seen_queries:
            return
        seen_queries.add(key)
        target.append(
            GeneratedSearchQuery(
                topic=cleaned_topic,
                geographies=tuple(selected_geographies),
                industries=tuple(selected_industries),
                query=query,
                exploration=exploration,
            )
        )

    if cleaned_geographies and cleaned_industries:
        for geography in cleaned_geographies:
            for industry in cleaned_industries:
                add(
                    focused,
                    (cleaned_topic, geography, industry),
                    (geography,),
                    (industry,),
                    False,
                )
    elif cleaned_geographies:
        for geography in cleaned_geographies:
            add(focused, (cleaned_topic, geography), (geography,), (), False)
    elif cleaned_industries:
        for industry in cleaned_industries:
            add(focused, (cleaned_topic, industry), (), (industry,), False)
    else:
        add(focused, (cleaned_topic,), (), (), False)

    # Removing one configured dimension broadens coverage without inventing a
    # geography or industry that the caller did not request.
    if cleaned_industries:
        for industry in cleaned_industries:
            add(exploratory, (cleaned_topic, industry), (), (industry,), True)
    if cleaned_geographies:
        for geography in cleaned_geographies:
            add(exploratory, (cleaned_topic, geography), (geography,), (), True)
    add(exploratory, (cleaned_topic,), (), (), True)

    for modifier in (
        "emerging developments",
        "new market entrants",
        "adjacent opportunities",
        "policy and regulatory change",
    ):
        add(exploratory, (cleaned_topic, modifier), (), (), True)

    return select_strategy_mix(
        [*focused, *exploratory],
        limit=max_queries,
        exploration_ratio=exploration_ratio,
    )


def _clean_term(value: str) -> str:
    return " ".join(str(value).split())


def _unique_terms(values: Sequence[str]) -> Tuple[str, ...]:
    result = []
    seen = set()
    for value in values:
        cleaned = _clean_term(value)
        key = cleaned.casefold()
        if not cleaned or key in seen:
            continue
        seen.add(key)
        result.append(cleaned)
    return tuple(result)
