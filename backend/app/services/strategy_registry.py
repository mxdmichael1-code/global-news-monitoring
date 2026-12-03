"""Persistence and selection facade for generated search strategies.

负责查询去重、保存候选策略，并生成探索/利用混合批次。
"""

from typing import List, Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SearchStrategy
from app.schemas import SearchStrategyGenerate
from app.services.search_strategy import generate_search_queries, select_strategy_mix


class SearchStrategyNotFound(LookupError):
    """Raised when a requested persisted strategy does not exist."""

    pass


class SearchStrategyRegistry:
    """Database-backed lifecycle for generated search-query strategies."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def generate(
        self,
        payload: SearchStrategyGenerate,
        exploration_ratio: float = 0.30,
    ) -> List[SearchStrategy]:
        """Generate candidates, reuse active duplicates, and persist new rows."""

        candidates = generate_search_queries(
            topic=payload.topic,
            geographies=payload.geographies,
            industries=payload.industries,
            max_queries=payload.max_queries,
            exploration_ratio=exploration_ratio,
        )
        records = []
        for candidate in candidates:
            existing = await self.session.scalar(
                select(SearchStrategy).where(
                    SearchStrategy.query == candidate.query,
                    SearchStrategy.active.is_(True),
                )
            )
            if existing:
                records.append(existing)
                continue
            record = SearchStrategy(
                topic=candidate.topic,
                geographies=list(candidate.geographies),
                industries=list(candidate.industries),
                query=candidate.query,
                frequency=payload.frequency,
                exploration=candidate.exploration,
                active=True,
            )
            self.session.add(record)
            records.append(record)
        await self.session.commit()
        for record in records:
            await self.session.refresh(record)
        return records

    async def get(self, strategy_id: str) -> SearchStrategy:
        record = await self.session.get(SearchStrategy, strategy_id)
        if record is None:
            raise SearchStrategyNotFound(
                "Search strategy '%s' was not found" % strategy_id
            )
        return record

    async def list(self, active: Optional[bool] = None, limit: int = 500):
        statement = select(SearchStrategy)
        if active is not None:
            statement = statement.where(SearchStrategy.active.is_(active))
        statement = statement.order_by(
            SearchStrategy.value_score.desc(), SearchStrategy.created_at.desc()
        ).limit(limit)
        return list((await self.session.scalars(statement)).all())

    async def next_mix(
        self, limit: int = 10, exploration_ratio: float = 0.30
    ) -> List[SearchStrategy]:
        """Return the next bounded exploit/explore mix without mutating it."""

        candidates = await self.list(active=True, limit=1000)
        return select_strategy_mix(candidates, limit, exploration_ratio)
