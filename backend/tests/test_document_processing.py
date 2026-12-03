"""Tests for converting provider-specific results into neutral documents."""

from app.schemas import SearchResult
from app.services.document_processing import (
    build_document_payload,
    search_result_to_document,
)


def test_search_result_becomes_retrieval_neutral_document_payload():
    result = SearchResult(
        id="result-1",
        title="  Battery   maker expands  ",
        url="https://example.com/news/1",
        snippet="  A new   production line. ",
        source_name=" Example News ",
        published_date=" 2026-08-01 ",
        language=" en ",
        provider="fake-search",
        retrieval_confidence=0.82,
    )

    document = search_result_to_document(result)
    values = document.to_record_values()

    assert document.title == "Battery maker expands"
    assert document.snippet == "A new production line."
    assert document.published_date == "2026-08-01"
    assert document.content is None
    assert document.content_available is False
    assert document.content_hash is None
    assert document.evidence_level == "discovery_signal"
    assert document.metadata_json == {
        "provider": "fake-search",
        "search_result_id": "result-1",
        "retrieval_confidence": 0.82,
        "source_name": "Example News",
        "language": "en",
    }
    assert "retrieval_method" not in values
    assert "source_id" not in values


def test_full_content_hash_is_stable_across_whitespace_variants():
    first = build_document_payload(
        title="Title",
        url="https://example.com/a",
        content="First paragraph\n\nSecond paragraph",
    )
    second = build_document_payload(
        title="Title",
        url="https://example.com/a",
        content=" First paragraph  Second paragraph ",
    )

    assert first.content_available is True
    assert first.content_hash == second.content_hash
    assert len(first.content_hash or "") == 64
