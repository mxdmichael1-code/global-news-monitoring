"""Integration tests proving API_ONLY and API_AND_CRAWLER stay isolated."""

from pathlib import Path
from typing import Optional

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.schemas import SearchResult
from app.search.providers import InMemorySearchProvider
from app.services.http_probe import ProbeResponse


class MutableProbe:
    def __init__(self) -> None:
        self.blocked = False
        self.calls = []

    async def get(self, url: str, headers: Optional[dict] = None) -> ProbeResponse:
        self.calls.append(url)
        if url.endswith("/robots.txt"):
            body = (
                b"User-agent: *\nDisallow: /"
                if self.blocked
                else b"User-agent: *\nAllow: /"
            )
            return ProbeResponse(200, url, {"content-type": "text/plain"}, body, [])
        if url.endswith(("/feed", "/rss.xml", "/sitemap.xml")):
            return ProbeResponse(404, url, {"content-type": "text/plain"}, b"", [])
        body = b"<html><body>" + (b"Official public source announcement. " * 8) + b"</body></html>"
        return ProbeResponse(200, url, {"content-type": "text/html"}, body, [])

    async def aclose(self) -> None:
        return None


def provider() -> InMemorySearchProvider:
    return InMemorySearchProvider(
        "demo",
        [
            SearchResult(
                title="Japan policy update",
                url="https://example.com/news",
                sourceName="Example Ministry",
                provider="demo",
                retrievalConfidence=0.91,
            )
        ],
    )


def settings(path: Path, mode: str) -> Settings:
    return Settings(
        database_url="sqlite+aiosqlite:///%s" % path,
        retrieval_mode=mode,
        scheduler_enabled=False,
    )


def test_api_only_never_calls_source_probe(tmp_path: Path):
    probe = MutableProbe()
    app = create_app(settings(tmp_path / "api-only.db", "API_ONLY"), [provider()], probe)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/discovery/search",
            json={"query": "Japan semiconductor policy", "qualify": True},
        )
        assert response.status_code == 201, response.text
        source = response.json()["sources"][0]
        assert source["retrievalMethod"] == "search_api"
        assert source["currentRetrieval"] == "api_search"
        assert probe.calls == []
        preflight = client.post("/api/v1/sources/%s/preflight" % source["id"])
        assert preflight.status_code == 409


def test_api_only_accepts_frontend_cors_preflight(tmp_path: Path):
    app = create_app(settings(tmp_path / "api-only-cors.db", "API_ONLY"), [])
    with TestClient(app) as client:
        response = client.options(
            "/api/v1/health",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "GET",
            },
        )

    assert response.status_code == 200, response.text
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    assert "GET" in response.headers["access-control-allow-methods"]


def test_crawler_mode_rechecks_and_records_method_switch(tmp_path: Path):
    probe = MutableProbe()
    app = create_app(
        settings(tmp_path / "crawler.db", "API_AND_CRAWLER"), [provider()], probe
    )
    with TestClient(app) as client:
        created = client.post(
            "/api/v1/discovery/search",
            json={"query": "Japan semiconductor policy", "qualify": True},
        )
        assert created.status_code == 201, created.text
        source = created.json()["sources"][0]
        assert source["retrievalMethod"] == "crawler"

        probe.blocked = True
        switched = client.post("/api/v1/sources/%s/preflight" % source["id"])
        assert switched.status_code == 200, switched.text
        assert switched.json()["retrievalMethod"] == "search_api"

        history = client.get("/api/v1/sources/%s/history" % source["id"])
        assert history.status_code == 200
        assert [item["newMethod"] for item in history.json()] == [
            "search_api",
            "crawler",
        ]
