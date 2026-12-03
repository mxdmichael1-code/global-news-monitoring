"""Background requalification scheduler for registered sources.

调度器只刷新合规判定，不会直接下载或保存文章。
"""

import asyncio
import logging
from contextlib import suppress
from datetime import datetime, timezone
from typing import List, Tuple

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.services.qualification import SourceQualificationEngine
from app.services.registry import SourceRepository


logger = logging.getLogger(__name__)


class VerificationScheduler:
    """Revalidates retrieval decisions; it does not crawl or copy articles."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        qualifier: SourceQualificationEngine,
        default_check_frequency_minutes: int,
        interval_seconds: int,
        batch_size: int,
    ) -> None:
        self.session_factory = session_factory
        self.qualifier = qualifier
        self.default_check_frequency_minutes = default_check_frequency_minutes
        self.interval_seconds = interval_seconds
        self.batch_size = batch_size
        self._task = None
        self._lock = asyncio.Lock()

    def start(self) -> None:
        """Start one background loop; repeated calls are idempotent."""

        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        """Cancel and join the background loop if it is running."""

        if self._task:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
            self._task = None

    async def run_once(self) -> Tuple[int, int, List[str]]:
        """Requalify one due batch and return checked/changed/source IDs.

        锁防止手动触发与定时循环重叠执行。
        """

        if self._lock.locked():
            return 0, 0, []
        async with self._lock:
            checked = 0
            changed = 0
            source_ids: List[str] = []
            async with self.session_factory() as session:
                repository = SourceRepository(
                    session, self.default_check_frequency_minutes
                )
                sources = await repository.list_due(
                    datetime.now(timezone.utc), self.batch_size
                )
                for source in sources:
                    try:
                        report = await self.qualifier.qualify(source)
                        method_changed = await repository.apply_qualification(source, report)
                    except Exception:
                        logger.exception("Qualification failed for source %s", source.id)
                        continue
                    checked += 1
                    changed += int(method_changed)
                    source_ids.append(source.id)
            return checked, changed, source_ids

    async def _loop(self) -> None:
        while True:
            try:
                await self.run_once()
            except Exception:
                logger.exception("Scheduled source verification failed")
            await asyncio.sleep(self.interval_seconds)
