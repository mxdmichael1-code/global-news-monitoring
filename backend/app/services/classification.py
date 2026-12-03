"""Interface for optional source-level classification adapters.

分类边界只描述“来源”，不在此处分类文章或事件。
"""

from typing import Protocol

from app.schemas import SourceClassification


class SourceClassifier(Protocol):
    """Future source-only classifier contract.

    Implementations may classify authority and institutional type for a source.
    Article/event extraction is intentionally outside this interface.
    """

    async def classify_source(self, url: str) -> SourceClassification:
        """Return a validated classification for one public source URL."""

        ...
