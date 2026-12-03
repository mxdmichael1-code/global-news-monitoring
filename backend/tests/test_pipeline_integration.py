"""End-to-end offline tests for search, registry, documents, logs, and feedback."""

from pathlib import Path
from typing import Optional

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.schemas import SearchResult
from app.search.providers import InMemorySearchProvider
from app.services.http_probe import ProbeResponse


class NoNetworkProbe:
    def __init__(self) -> None:
        self.calls = []

    async def get(self, url: str, headers: Optional[dict] = None) -> ProbeResponse:
        self.calls.append(url)
        raise AssertionError("API_ONLY integration must not probe source websites")

    async def aclose(self) -> None:
        return None


def configuration_payload():
    return {
        "objectiveType": "Market Expansion",
        "objective": "Track overseas semiconductor policy and investment opportunities.",
        "focus": ["market entry", "regulatory changes"],
        "regions": [
            {"region": "Europe", "weight": 60, "enabled": True},
            {"region": "Asia", "weight": 40, "enabled": True},
        ],
        "industries": [
            {"industry": "Semiconductors", "weight": 100, "enabled": True}
        ],
        "sourcePreferences": [
            {"sourceType": "government", "priority": 5},
            {"sourceType": "company", "priority": 4},
        ],
        "budgets": [
            {
                "provider": "demo",
                "monthlyLimit": 100,
                "currentUsage": 0,
                "priority": 5,
                "allocationPercent": 100,
            }
        ],
        "explorationRatio": 0.3,
        "supervisorAutoApprove": False,
        "retrievalMode": "API_AND_CRAWLER",
    }


def test_observable_api_only_strategy_pipeline_and_governance(tmp_path: Path):
    provider = InMemorySearchProvider(
        "demo",
        [
            SearchResult(
                title="European semiconductor policy update",
                url="https://example.com/policy/1",
                snippet="A search-result discovery signal that still requires source verification.",
                sourceName="Example Policy Source",
                provider="demo",
                retrievalConfidence=0.88,
            )
        ],
    )
    probe = NoNetworkProbe()
    settings = Settings(
        database_url="sqlite+aiosqlite:///%s" % (tmp_path / "pipeline.db"),
        retrieval_mode="API_ONLY",
        scheduler_enabled=False,
    )
    app = create_app(settings, providers=[provider], probe_client=probe)

    with TestClient(app) as client:
        saved = client.put(
            "/api/v1/intelligence/configuration", json=configuration_payload()
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["retrievalMode"] == "API_ONLY"

        generated = client.post(
            "/api/v1/search-strategies/generate?exploration_ratio=0.3",
            json={
                "topic": "semiconductor policy update",
                "geographies": ["Europe"],
                "industries": ["Semiconductors"],
                "frequency": "daily",
                "maxQueries": 3,
            },
        )
        assert generated.status_code == 201, generated.text
        strategy_id = generated.json()[0]["id"]

        executed = client.post(
            "/api/v1/search-strategies/%s/run" % strategy_id,
            json={
                "provider": "demo",
                "estimatedCost": 10,
                "extractEvents": False,
                "country": "Germany",
                "continent": "Europe",
            },
        )
        assert executed.status_code == 200, executed.text
        payload = executed.json()
        assert payload["run"]["resultsCount"] == 1
        assert payload["sources"][0]["currentRetrieval"] == "api_search"
        assert payload["sources"][0]["country"] == "Germany"
        assert payload["sources"][0]["continent"] == "Europe"
        assert payload["documents"][0]["evidenceLevel"] == "discovery_signal"
        assert payload["documents"][0]["metadataJson"]["snippet_is_verified_fact"] is False
        assert probe.calls == []

        logs = client.get(
            "/api/v1/pipeline-runs/%s/logs" % payload["run"]["id"]
        )
        assert logs.status_code == 200
        assert [item["stage"] for item in logs.json()] == [
            "search_strategy",
            "search_api",
            "source_registry",
            "retrieval_routing",
            "document_processing",
        ]

        feedback = client.post(
            "/api/v1/search-runs/%s/feedback" % payload["run"]["id"],
            json={
                "relevantEvents": 1,
                "industriesCovered": ["Semiconductors"],
                "actualCost": 10,
            },
        )
        assert feedback.status_code == 200, feedback.text
        assert feedback.json()["valueScore"] == 0.1

        runs = client.get("/api/v1/search-runs?limit=10")
        assert runs.status_code == 200, runs.text
        assert runs.json()[0]["id"] == payload["run"]["id"]

        activity = client.post(
            "/api/v1/agents/activity",
            json={
                "agent": "review_agent",
                "status": "review",
                "currentTask": "Review Germany business-news candidates",
                "payload": {"country": "Germany", "action": "monitor"},
                "decision": "Monitor Germany business-news search",
                "reason": "No candidate crossed the configured materiality threshold.",
                "expectedImpact": "Retain baseline results without another query.",
                "actions": [{"type": "monitor", "country": "Germany"}],
            },
        )
        assert activity.status_code == 201, activity.text
        statuses = client.get("/api/v1/agents/status")
        assert statuses.status_code == 200, statuses.text
        review_status = next(
            item for item in statuses.json() if item["agent"] == "review_agent"
        )
        assert review_status["status"] == "review"
        assert "Germany" in review_status["currentTask"]
        decisions = client.get("/api/v1/decisions")
        assert decisions.status_code == 200, decisions.text
        assert any(
            item["agent"] == "review_agent"
            and item["decision"] == "Monitor Germany business-news search"
            and item["approvalStatus"] == "auto-approved"
            for item in decisions.json()
        )

        command = client.post(
            "/api/v1/agents/command",
            json={"message": "Focus more on Semiconductors"},
        )
        assert command.status_code == 200, command.text
        assert command.json()["requiresApproval"] is True
        decision_id = command.json()["proposedDecision"]["id"]
        approved = client.post("/api/v1/decisions/%s/approve" % decision_id)
        assert approved.status_code == 200, approved.text
        assert approved.json()["approvalStatus"] == "approved"
