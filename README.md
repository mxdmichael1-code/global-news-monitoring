# Global Intelligence Monitoring System

A local-first intelligence dashboard and a compliant FastAPI backend for discovering public information sources, deciding how they may be monitored, controlling retrieval budgets, and producing source-independent documents and candidate events.

New to the repository? Start with [CODE_WALKTHROUGH.md](./CODE_WALKTHROUGH.md), a bilingual English/Chinese guide that explains the architecture, live-versus-demo boundaries, search and crawler flows, governance, databases, tests, and a recommended reading order.

The system is deliberately split into four layers:

```mermaid
flowchart TD
    UI["Intelligence configuration and dashboard"] --> GOV["Supervisor and governance layer"]
    GOV --> STRAT["Search strategy and coverage agents"]
    STRAT --> RET["Retrieval management"]
    RET --> API["Configured search APIs"]
    RET --> CRAWL["Compliant public-page crawler"]
    API --> DOC["Neutral document layer"]
    CRAWL --> DOC
    DOC --> EVT["Pluggable event extraction"]
    EVT --> KB["Event knowledge base"]
    KB --> UI
    KB --> GOV
```

The default mode is `API_ONLY`. It performs no source-site HTTP probes and no crawling. `API_AND_CRAWLER` adds qualification and persistent public-source monitoring without changing the document or event contracts.

## What is implemented

- Pluggable JSON search-provider interface, configured entirely from environment variables.
- Search strategy generation with configurable exploration/exploitation and governance-aware priority scores.
- Source registry, source qualification, retrieval routing, method-change history, and scheduled re-verification.
- Fail-closed URL safety checks, robots.txt checks, public-access checks, RSS/sitemap/API discovery, rate limits, page budgets, ETag caching, and `304 Not Modified` handling.
- Neutral documents for both `api_search` and `crawler` inputs.
- Pluggable event extractor contract and multidimensional candidate-event storage. Discovery snippets remain explicitly unverified and cannot become verified facts automatically.
- Intelligence configuration, geographic and industry allocation, source preferences, provider budgets, spend ledger, persistent agent context, explainable decisions, approval/rejection, coverage gaps, and expansion recommendations.
- Frontend pages for the global dashboard, control center, agent command center, and decision history.
- Observable pipeline logs and OpenAPI documentation.

No login bypass, CAPTCHA bypass, paywall bypass, private-database access, personal-profile harvesting, or robots.txt circumvention is implemented.

## Project structure

```text
.
├── app/
│   ├── page.tsx                 # global dashboard
│   ├── settings/page.tsx        # intelligence control center
│   ├── agents/page.tsx          # agent command center
│   └── decisions/page.tsx       # decision history
├── components/
│   ├── Dashboard/               # map and monitoring UI
│   └── Governance/              # shared governance shell
├── lib/governanceApi.ts         # typed backend client and safe demo fallback
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI routes and dependency composition
│   │   ├── models.py            # SQLAlchemy schema
│   │   ├── schemas.py           # JSON contracts
│   │   ├── search/providers.py  # provider abstraction and JSON adapter
│   │   └── services/            # qualification, routing, crawler, agents, pipeline
│   ├── tests/                    # backend unit and integration tests
│   ├── compose.yaml              # optional local PostgreSQL
│   ├── pyproject.toml
│   └── .env.example
├── .env.example                 # frontend API URL
└── package.json
```

## Database schema

SQLite is the zero-configuration local default; PostgreSQL is supported through the same async SQLAlchemy models.

| Table | Purpose |
| --- | --- |
| `source_registry` | identity, confidence, usefulness, qualification state, cache validators, and current retrieval route |
| `source_history` | append-only retrieval-method changes with reason and timestamp |
| `search_strategy` | generated queries, dimensions, frequency, exploration flag, priority, and learned value |
| `search_run` | provider, result counts, cost, feedback, and search-value score |
| `pipeline_log` | observable stage-by-stage execution messages |
| `document` | source-independent retrieval records and evidence level |
| `event` | multidimensional candidate intelligence events |
| `intelligence_configuration` | business objective and supervision settings |
| `region_priority`, `industry_priority` | enabled target allocations; each enabled set must total 100% |
| `source_preference` | source-type priority from 1 to 5 |
| `retrieval_budget`, `budget_ledger` | monthly provider limits, usage, allocation, and auditable charges |
| `agent_context` | bounded persistent memory of decisions and outcomes |
| `agent_decision` | reasoning, expected/cost impact, actions, and approval state |

## Environment variables

Copy the examples before running:

```bash
cp .env.example .env.local
cp backend/.env.example backend/.env
```

Important backend settings:

| Variable | Default | Meaning |
| --- | --- | --- |
| `SOURCE_INTEL_RETRIEVAL_MODE` | `API_ONLY` | `API_ONLY` or `API_AND_CRAWLER`; change requires backend restart |
| `SOURCE_INTEL_DATABASE_URL` | local SQLite | Async SQLAlchemy connection URL |
| `SOURCE_INTEL_SEARCH_PROVIDER_CONFIGS` | `[]` | JSON array of provider adapter configurations |
| `SOURCE_INTEL_SCHEDULER_ENABLED` | `false` | Enables scheduled re-verification in crawler mode |
| `SOURCE_INTEL_CRAWLER_REQUEST_DELAY_SECONDS` | `2` | Minimum per-domain delay |
| `SOURCE_INTEL_CRAWLER_MAX_PAGES_PER_RUN` | `20` | Hard page budget per crawl run |
| `NEXT_PUBLIC_SOURCE_INTEL_API_URL` | `http://127.0.0.1:8000` | Frontend API base URL |

Search credentials are named by a provider configuration's `apiKeyEnv` field and remain server-side. No provider or secret is hardcoded. Doubao/Volcano Engine can be configured with `type: "doubao_responses"`; its Responses API Web Search citations are normalized into discovery signals.

Dashboard country runs are mapping-driven. Editing a country profile saves it to the device-local default mapping unless the operator explicitly unchecks that mapping. Manual waves run a three-country queue: a Discovery Agent persists and executes one country-level `Business news <country>` baseline, a Review Agent assesses materiality, and a separate Deep-dive Agent may persist one focused follow-up. Existing strategies remain active and are never replaced by this flow.

## Run locally

Prerequisites: Node.js 22.13 or later and Python 3.9 or later.

From any terminal:

```bash
cd "/Users/macbook/Documents/Global news monitoring system"
npm install
python3 -m venv backend/.venv
backend/.venv/bin/pip install --upgrade pip
backend/.venv/bin/pip install -e './backend[dev]'
cp .env.example .env.local
cp backend/.env.example backend/.env
```

Start the backend in terminal 1:

```bash
cd "/Users/macbook/Documents/Global news monitoring system"
npm run backend:dev
```

Start the frontend in terminal 2:

```bash
cd "/Users/macbook/Documents/Global news monitoring system"
npm run dev
```

Open:

- Dashboard: <http://localhost:3000>
- Control center: <http://localhost:3000/settings>
- Agent command center: <http://localhost:3000/agents>
- Decision history: <http://localhost:3000/decisions>
- Backend OpenAPI: <http://127.0.0.1:8000/docs>

The frontend shows a clearly labelled demo state if the backend is unavailable. With both processes running it changes to the live-backend state.

### Optional PostgreSQL

```bash
cd "/Users/macbook/Documents/Global news monitoring system/backend"
docker compose up -d postgres
```

Then set this in `backend/.env` and restart the backend:

```dotenv
SOURCE_INTEL_DATABASE_URL=postgresql+asyncpg://source_intel:source_intel@127.0.0.1:5432/source_intel
```

## Retrieval modes

### `API_ONLY`

- Search APIs are the discovery mechanism.
- No robots request, website probe, or crawl is made.
- Results create source candidates and `api_search` documents.
- Search snippets carry `evidenceLevel: "discovery_signal"`; they are not verified facts.

### `API_AND_CRAWLER`

- Discovered sources enter qualification.
- The URL guard rejects unsafe schemes, credentials, private/reserved targets, and nonstandard ports.
- Robots and public access are rechecked before every crawl.
- Routing is deterministic: compliant/public/extractable becomes `crawler`; otherwise usable search evidence becomes `search_api`; otherwise `inactive`.
- A route change is recorded in `source_history`; sources are retained instead of immediately deleted.

## Configure a search provider

The provider adapter maps documented JSON responses without coupling the pipeline to one vendor. Example:

```dotenv
SEARCH_API_KEY=replace-me
SOURCE_INTEL_SEARCH_PROVIDER_CONFIGS=[{"name":"my-provider","endpoint":"https://api.example.com/search","queryParam":"q","apiKeyEnv":"SEARCH_API_KEY","apiKeyHeader":"Authorization","resultsPath":"items","fields":{"title":"title","url":"link","snippet":"snippet","sourceName":"displayLink","publishedDate":"published","language":"language","retrievalConfidence":"score"}}]
```

Restart the backend and confirm the adapter is loaded:

```bash
curl http://127.0.0.1:8000/api/v1/search-providers
```

## Example source discovery

With a configured provider:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/discovery/search \
  -H 'Content-Type: application/json' \
  -d '{
    "query": "Japan semiconductor policy update",
    "region": "Asia",
    "industry": "Semiconductor",
    "provider": "my-provider",
    "qualify": false,
    "estimatedCost": 0.02
  }'
```

For a deterministic local test with no external API, ingest a documented search result:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/discovery/ingest \
  -H 'Content-Type: application/json' \
  -d '{
    "region": "Asia",
    "industry": "Semiconductor",
    "qualify": false,
    "results": [{
      "title": "Semiconductor policy update",
      "url": "https://www.meti.go.jp/english/",
      "snippet": "Unverified discovery signal from a search provider.",
      "sourceName": "METI Japan",
      "publishedDate": "2026-08-02",
      "language": "en",
      "provider": "local-example",
      "retrievalConfidence": 0.9
    }]
  }'
```

The response has the same shape in either case:

```json
{
  "results": [{
    "id": "generated-id",
    "title": "Semiconductor policy update",
    "url": "https://www.meti.go.jp/english/",
    "provider": "local-example",
    "retrievalConfidence": 0.9
  }],
  "sources": [{
    "id": "generated-source-id",
    "name": "METI Japan",
    "domain": "www.meti.go.jp",
    "retrievalMethod": "search_api",
    "currentRetrieval": "api_search",
    "status": "candidate"
  }]
}
```

## Example adaptive search run

Generate governance-aware strategies:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/search-strategies/generate \
  -H 'Content-Type: application/json' \
  -d '{
    "topic": "Monitor semiconductor policy updates",
    "geographies": ["Japan", "European Union", "United States", "China"],
    "industries": ["Semiconductor"],
    "frequency": "daily",
    "maxQueries": 8
  }'
```

Run one strategy after configuring a provider:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/search-strategies/STRATEGY_ID/run \
  -H 'Content-Type: application/json' \
  -d '{"provider":"my-provider","estimatedCost":0.02,"extractEvents":false}'
```

Submit outcome feedback; the value model is relevant intelligence divided by actual search cost:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/search-runs/RUN_ID/feedback \
  -H 'Content-Type: application/json' \
  -d '{"relevantEvents":15,"industriesCovered":["Semiconductor"],"actualCost":0.02}'
```

Inspect the run's stage log:

```bash
curl http://127.0.0.1:8000/api/v1/pipeline-runs/RUN_ID/logs
```

Example stages include `strategy`, `search`, `source_registry`, `document_processing`, `event_extraction`, and `feedback` with a status, message, timestamp, and structured details.

## Example event contract

An event extractor may produce this source-independent record:

```json
{
  "title": "Japan announces semiconductor investment support",
  "summary": "A candidate structured event pending evidence review.",
  "eventTypes": ["Policy Change", "Industry Development"],
  "countries": ["Japan"],
  "continents": ["Asia"],
  "industries": ["Semiconductor"],
  "organizations": ["METI Japan"],
  "actions": ["announce", "invest"],
  "sourceDocuments": ["document-id"],
  "status": "candidate"
}
```

Event extraction is intentionally provider-neutral. The repository includes the interface and validation boundary, not a hardcoded model vendor or a claim that snippets are verified article content.

## Governance and supervision API examples

Read the active objective and allocations:

```bash
curl http://127.0.0.1:8000/api/v1/intelligence/configuration
```

Ask the supervisor for an explainable proposal:

```bash
curl -X POST http://127.0.0.1:8000/api/v1/agents/command \
  -H 'Content-Type: application/json' \
  -d '{"message":"Focus more on semiconductor suppliers in Europe"}'
```

Commands create proposals; they do not silently mutate priorities. Review them in `/agents` or `/decisions`, then approve or reject explicitly. Approval records state and still does not start retrieval on its own.

## Verification

```bash
cd "/Users/macbook/Documents/Global news monitoring system"
npm run lint
npm test
npm run backend:test
```

`npm test` includes a production build plus rendered checks for the dashboard, control center, agent command center, and decision history. The backend suite covers qualification, SSRF-style URL protections, deterministic routing, cache-aware crawling, provider mapping, document normalization, search learning, governance validation, monthly budgets, concurrent budget enforcement, agent commands, and end-to-end pipeline behavior.

Latest local verification (2026-08-03):

```text
Frontend lint:             PASS
Frontend production build: PASS
Rendered routes/controls:   5 PASS
Offline backend tests:     81 PASS
Offline-test network calls: 0
```

## Compliance boundary

Allowed inputs are public webpages, public RSS feeds, public APIs, public government information, company announcements, and reports intentionally made public by their publishers. The system fails closed when it cannot establish safe access. Playwright/browser automation is not part of the crawler and would only be appropriate later for publicly accessible JavaScript-rendered pages that remain allowed by the source's access policy and robots rules.
