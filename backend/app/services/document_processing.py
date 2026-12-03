"""Normalize provider and crawler output into retrieval-neutral documents.

此模块将“取得方式”与“文档内容”分离，并显式保留证据等级。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Any, Dict, Mapping, Optional

from app.schemas import SearchResult


@dataclass(frozen=True)
class NeutralDocumentPayload:
    """Document fields shared by search and crawler retrieval paths.

    Retrieval method, source ID, search-run ID, and retrieval timestamp are
    intentionally assigned by the persistence/orchestration layer.
    """

    title: str
    url: str
    snippet: Optional[str]
    content: Optional[str]
    published_date: Optional[str]
    content_available: bool
    evidence_level: str
    content_hash: Optional[str]
    metadata_json: Mapping[str, Any]

    def to_record_values(self) -> Dict[str, Any]:
        """Return a fresh dict suitable for the neutral ``DocumentRecord`` fields."""

        return {
            "title": self.title,
            "url": self.url,
            "snippet": self.snippet,
            "content": self.content,
            "published_date": self.published_date,
            "content_available": self.content_available,
            "evidence_level": self.evidence_level,
            "content_hash": self.content_hash,
            "metadata_json": dict(self.metadata_json),
        }


def search_result_to_document(result: SearchResult) -> NeutralDocumentPayload:
    """Normalize an API ``SearchResult`` into the neutral document contract.

    搜索摘要只是发现信号，不会被当作已验证的全文。
    """

    metadata: Dict[str, Any] = {
        "provider": result.provider,
        "search_result_id": result.id,
        "retrieval_confidence": result.retrieval_confidence,
    }
    if result.source_name:
        metadata["source_name"] = _clean_inline_text(result.source_name)
    if result.language:
        metadata["language"] = _clean_inline_text(result.language)

    return build_document_payload(
        title=result.title,
        url=str(result.url),
        snippet=result.snippet,
        published_date=result.published_date,
        content=None,
        evidence_level="discovery_signal",
        metadata_json=metadata,
    )


def build_document_payload(
    *,
    title: str,
    url: str,
    snippet: Optional[str] = None,
    content: Optional[str] = None,
    published_date: Optional[str] = None,
    evidence_level: str = "discovery_signal",
    metadata_json: Optional[Mapping[str, Any]] = None,
) -> NeutralDocumentPayload:
    """Build the shared payload and hash full content when it is available.

    哈希基于规范化空白后的内容，因此排版差异不会伪造内容变更。
    """

    cleaned_title = _clean_inline_text(title)
    cleaned_url = str(url).strip()
    if not cleaned_title:
        raise ValueError("document title must not be blank")
    if not cleaned_url:
        raise ValueError("document URL must not be blank")

    cleaned_snippet = _optional_inline_text(snippet)
    cleaned_content = content.strip() if content and content.strip() else None
    content_hash = None
    if cleaned_content is not None:
        canonical_content = " ".join(cleaned_content.split())
        content_hash = hashlib.sha256(canonical_content.encode("utf-8")).hexdigest()

    return NeutralDocumentPayload(
        title=cleaned_title,
        url=cleaned_url,
        snippet=cleaned_snippet,
        content=cleaned_content,
        published_date=_optional_inline_text(published_date),
        content_available=cleaned_content is not None,
        evidence_level=_clean_inline_text(evidence_level) or "discovery_signal",
        content_hash=content_hash,
        metadata_json=dict(metadata_json or {}),
    )


def _clean_inline_text(value: str) -> str:
    return " ".join(str(value).split())


def _optional_inline_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    cleaned = _clean_inline_text(value)
    return cleaned or None
