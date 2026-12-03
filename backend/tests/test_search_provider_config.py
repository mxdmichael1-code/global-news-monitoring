"""Tests for configuration-driven JSON search provider mapping and validation."""

import httpx
import pytest

from app.search.providers import (
    ConfiguredJsonSearchProvider,
    DoubaoResponsesSearchProvider,
    configured_search_provider,
)


@pytest.mark.asyncio
async def test_configured_json_provider_maps_documented_api_shape(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["query"] = request.url.params.get("query")
        seen["region"] = request.url.params.get("market")
        seen["authorization"] = request.headers.get("Authorization")
        return httpx.Response(
            200,
            json={
                "data": {
                    "results": [
                        {
                            "headline": "Policy update",
                            "link": "https://example.com/policy",
                            "summary": "Discovery-only snippet",
                            "publisher": "Example Ministry",
                        }
                    ]
                }
            },
        )

    monkeypatch.setenv("TEST_SEARCH_KEY", "secret-token")
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = ConfiguredJsonSearchProvider(
        {
            "name": "configured",
            "endpoint": "https://search-api.example/v1/search",
            "queryParam": "query",
            "regionParam": "market",
            "apiKeyEnv": "TEST_SEARCH_KEY",
            "apiKeyHeader": "Authorization",
            "apiKeyPrefix": "Bearer ",
            "resultsPath": "data.results",
            "fields": {
                "title": "headline",
                "url": "link",
                "snippet": "summary",
                "sourceName": "publisher",
            },
        },
        client=client,
    )

    results = await provider.search("semiconductor policy", region="Europe")
    assert results[0].title == "Policy update"
    assert results[0].source_name == "Example Ministry"
    assert seen == {
        "query": "semiconductor policy",
        "region": "Europe",
        "authorization": "Bearer secret-token",
    }
    await client.aclose()


def test_configured_provider_requires_https():
    with pytest.raises(ValueError, match="HTTPS"):
        ConfiguredJsonSearchProvider(
            {"name": "unsafe", "endpoint": "http://search-api.example/search"}
        )


@pytest.mark.asyncio
async def test_doubao_responses_provider_maps_url_citations(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["authorization"] = request.headers.get("Authorization")
        seen["payload"] = request.content.decode("utf-8")
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "output": [
                    {"type": "web_search_call", "status": "completed"},
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": "A source-grounded discovery summary.",
                                "annotations": [
                                    {
                                        "type": "url_citation",
                                        "url": "https://example.gov/policy",
                                        "title": "Official policy update",
                                    },
                                    {
                                        "type": "url_citation",
                                        "url": "https://example.gov/policy",
                                        "title": "Duplicate citation",
                                    },
                                    {
                                        "type": "url_citation",
                                        "url": "https://reports.example.com/download/123",
                                        "title": "Blocked report reseller",
                                    },
                                ],
                            }
                        ],
                    },
                ],
            },
        )

    monkeypatch.setenv("TEST_DOUBAO_KEY", "doubao-secret")
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = DoubaoResponsesSearchProvider(
        {
            "type": "doubao_responses",
            "name": "doubao-web-search",
            "model": "doubao-test-model",
            "apiKeyEnv": "TEST_DOUBAO_KEY",
            "excludedDomains": ["reports.example.com"],
        },
        client=client,
    )

    results = await provider.search(
        "semiconductor policy", region="Asia", industry="Semiconductor"
    )

    assert len(results) == 1
    assert results[0].title == "Official policy update"
    assert results[0].source_name == "example.gov"
    assert results[0].snippet == "A source-grounded discovery summary."
    assert seen["authorization"] == "Bearer doubao-secret"
    assert '"tools":[{"type":"web_search"}]' in seen["payload"].replace(" ", "")
    assert "Geographic focus: Asia" in seen["payload"]
    assert "document-sharing libraries" in seen["payload"]
    await client.aclose()


@pytest.mark.asyncio
async def test_doubao_provider_uses_citation_local_snippets(monkeypatch):
    answer = (
        "Mexico approved a new tax rule for exporters. [1]\n"
        "Canada announced a battery factory expansion. [2]"
    )

    def handler(_: httpx.Request) -> httpx.Response:
        mexico_marker = answer.index("[1]")
        canada_marker = answer.index("[2]")
        return httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": answer,
                                "annotations": [
                                    {
                                        "type": "url_citation",
                                        "url": "https://economia.gob.mx/news/tax-rule",
                                        "title": "Mexico approves exporter tax rule",
                                        "start_index": mexico_marker,
                                        "end_index": mexico_marker + 3,
                                    },
                                    {
                                        "type": "url_citation",
                                        "url": "https://example.ca/news/battery-factory",
                                        "title": "Canada battery factory expansion",
                                        "start_index": canada_marker,
                                        "end_index": canada_marker + 3,
                                    },
                                ],
                            }
                        ],
                    }
                ]
            },
        )

    monkeypatch.setenv("TEST_DOUBAO_KEY", "doubao-secret")
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    provider = DoubaoResponsesSearchProvider(
        {
            "type": "doubao_responses",
            "name": "doubao-web-search",
            "model": "doubao-test-model",
            "apiKeyEnv": "TEST_DOUBAO_KEY",
        },
        client=client,
    )

    results = await provider.search("North American business news")

    assert len(results) == 2
    assert "Mexico approved" in results[0].snippet
    assert "Canada announced" not in results[0].snippet
    assert "Canada announced" in results[1].snippet
    assert "Mexico approved" not in results[1].snippet
    await client.aclose()


def test_provider_factory_selects_doubao_adapter():
    provider = configured_search_provider(
        {
            "type": "doubao_responses",
            "name": "doubao-web-search",
            "model": "doubao-test-model",
        },
        client=httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200))),
    )
    assert isinstance(provider, DoubaoResponsesSearchProvider)
