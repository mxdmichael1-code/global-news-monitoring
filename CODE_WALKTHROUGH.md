# Code Walkthrough / 代码导读

This guide explains the first-party code in this repository from a beginner's point of view. It focuses on what runs, how data moves, where records are stored, and which screens are live or demonstrational.

本文从初学者视角解释仓库中的自有代码，重点说明：什么代码会运行、数据如何流动、记录保存在哪里，以及哪些界面是真实数据、哪些是演示数据。

> Important / 重要：There are two applications and two database concepts. The vinext/React frontend and the FastAPI backend run separately. Product intelligence data is stored by FastAPI through SQLAlchemy. The `db/` directory is only an optional, currently empty Cloudflare D1 integration.
>
> 前端和后端是两个独立进程；产品情报数据由 FastAPI + SQLAlchemy 保存。`db/` 只是可选且目前为空的 Cloudflare D1 接口。

---

## 1. Thirty-second mental model / 30 秒总体理解

```mermaid
flowchart LR
    Browser["Browser / 浏览器"] --> UI["vinext + React UI"]
    UI -->|"health, search, governance"| API["FastAPI /api/v1"]
    API --> SQL["SQLAlchemy DB\nSQLite or PostgreSQL"]
    API --> Provider["Configured search API"]
    API -->|"only in API_AND_CRAWLER"| PublicWeb["Qualified public websites"]
    Worker["Cloudflare Worker"] --> UI
    Worker -. "optional, currently unused" .-> D1["Cloudflare D1"]
```

- **Frontend / 前端**: `app/`, `components/`, and `lib/` render the dashboard and governance pages.
- **Backend / 后端**: `backend/app/` exposes the API, performs searches, qualifies sources, optionally crawls public pages, and persists records.
- **Worker / 边缘入口**: `worker/index.ts` serves the vinext application and handles image optimization.
- **Product database / 产品数据库**: `backend/app/models.py` is the authoritative schema.
- **Optional edge database / 可选边缘数据库**: `db/` and `drizzle/` are placeholders and do not store intelligence records today.
- **Default safety mode / 默认安全模式**: `API_ONLY`; no source website is probed or crawled.

The central product pipeline is:

```text
configuration -> strategy -> search API -> source registry -> neutral document
              -> optional event extraction -> feedback/usefulness/governance

配置 -> 搜索策略 -> 搜索 API -> 来源注册表 -> 中立文档
     -> 可选事件提取 -> 反馈/价值评分/治理
```

---

## 2. What is live and what is demo? / 哪些是真实功能，哪些是演示？

This distinction is essential because one page can contain both live operations and seeded presentation data.

这一点非常重要：同一个页面可能同时包含真实操作和预置演示内容。

| Area / 区域 | Live behavior / 真实行为 | Demo or incomplete behavior / 演示或未完成部分 |
| --- | --- | --- |
| Dashboard runtime check | Calls backend `/health` and `/search-providers`. | Shows offline/unconfigured status if no usable backend/provider exists. |
| `RUN SEARCH` | When ready, creates and runs backend strategies and writes source, run, log, and document records. | When offline/unconfigured, only animates a local demo wave. |
| Dashboard map, counters, history, feed, drawer | Interactive filtering and navigation are real browser behavior. | Their displayed intelligence comes from `lib/mockData.ts`; a completed live search does **not** replace this seeded view. |
| Dashboard preferences | Filters and search configuration are genuinely saved to browser `localStorage`. | They are not shared between users or stored in the backend. |
| Settings page | Reads/writes backend configuration when connected. | On failure it uses clearly labelled demo data; failed saves are kept only as a local draft. |
| Agents page | Reads live statuses, gaps, recommendations, and sends deterministic backend commands when connected. | Offline results are generated from demo fixtures and are not persisted. |
| Decisions page | Reads persisted decisions and performs approval/rejection transitions when connected. | Offline approval/rejection updates only the local presentation result. |
| Search provider | The configuration-driven HTTPS adapter is implemented. | No provider is configured in the default `.env.example`; credentials and provider JSON must be supplied. |
| Crawler | Public-only qualification, rate limiting, conditional requests, and metadata storage are implemented. | Disabled in the default `API_ONLY` mode. It is not a general web spider and does not bypass restrictions. |
| Event extraction | A provider-neutral contract and event persistence are implemented. | The default app has no AI extractor adapter, so extraction requests return `503`. |
| Source classification | Deterministic baseline classification and a storage endpoint exist. | `SourceClassifier` is a future adapter contract; no AI classifier is wired by default. |
| Scheduler | Re-qualification loop is implemented. | Disabled by default and only starts in `API_AND_CRAWLER`. |
| D1 / Drizzle | Adapter, build packaging, and example schema exist. | Main `db/schema.ts` is empty and `.openai/hosting.json` has no D1 binding. |
| ChatGPT auth helper | Safe header parsing and redirect helpers exist. | No page currently imports or requires this helper. |

The frontend labels fallback states on purpose. A failed mutation is never presented as successfully persisted.

前端会明确标注回退状态；后端写入失败时，不会假装数据已经持久化。

---

## 3. Startup and process boundaries / 启动方式与进程边界

### 3.1 Frontend startup / 前端启动

`package.json` defines the main commands:

```bash
npm run dev      # vinext development server
npm run build    # production Worker build
npm run start    # run the production build
npm test         # build, then server-render smoke tests
npm run lint     # TypeScript/React linting
```

Startup path / 启动链路:

1. `vite.config.ts` loads vinext, the Cloudflare Vite plugin, and `build/sites-vite-plugin.ts`.
2. `worker/index.ts` becomes the Worker entry point.
3. `app/layout.tsx` creates document metadata, fonts, `<html>`, and `<body>`.
4. The App Router chooses `app/page.tsx`, `app/settings/page.tsx`, `app/agents/page.tsx`, or `app/decisions/page.tsx`.
5. Browser-side API modules read `NEXT_PUBLIC_SOURCE_INTEL_API_URL` and call the separate FastAPI service.

前端不会自动启动 Python 后端；需要另一个终端运行后端。

### 3.2 Backend startup / 后端启动

```bash
npm run backend:dev
```

This runs `uvicorn app.main:app` from `backend/`. Importing `backend/app/main.py` calls `create_app()` once and exposes the resulting FastAPI application as `app`.

导入 `backend/app/main.py` 时会调用一次 `create_app()`，并将结果导出为 FastAPI 的 `app`。

Backend startup path / 后端启动链路:

1. `Settings` reads `backend/.env` using the `SOURCE_INTEL_` prefix.
2. `create_database()` creates an async SQLAlchemy engine and session factory.
3. `create_app()` composes provider, qualifier, crawler, scheduler, repositories, pipeline, and governance dependencies.
4. The lifespan hook calls `Base.metadata.create_all()` to create missing tables.
5. The scheduler starts only if it is enabled **and** retrieval mode is `API_AND_CRAWLER`.
6. Shutdown closes the scheduler, provider clients, probe/crawler clients, and database engine.

### 3.3 Development addresses / 开发地址

- Frontend: `http://localhost:3000`
- Backend: `http://127.0.0.1:8000`
- OpenAPI UI: `http://127.0.0.1:8000/docs`
- Frontend API base setting: `.env.local`
- Backend settings: `backend/.env`

---

## 4. Repository map / 仓库目录地图

| Path / 路径 | Responsibility / 职责 |
| --- | --- |
| `app/` | App Router pages, root layout, auth helper, and page-level CSS. |
| `components/` | Reusable dashboard, map, source, search, navigation, and governance UI. |
| `lib/` | Browser state, API clients, geography transformations, and seeded demo data. |
| `backend/app/main.py` | FastAPI composition root, routes, exception mapping, and retrieval orchestration. |
| `backend/app/models.py` | Real SQLAlchemy product database tables. |
| `backend/app/schemas.py` | Pydantic request/response contracts and enums. |
| `backend/app/search/` | Pluggable search-provider interface and JSON API adapter. |
| `backend/app/services/` | Search strategy, registry, qualification, crawler, pipeline, governance, and scheduler logic. |
| `backend/tests/` | Fully offline backend unit/integration/compliance tests. |
| `tests/` | Built-Worker server-render smoke tests. |
| `worker/` | Cloudflare Worker request entry point. |
| `db/`, `drizzle/` | Optional empty D1/Drizzle path, separate from product storage. |
| `examples/d1/` | Example-only D1 table and route; not part of the product runtime. |
| `public/` | Map topology, icons, favicon, and social preview image. |
| `build/` | First-party Vite packaging helper. |
| `.openai/hosting.json` | Optional D1/R2 binding names for hosting. |

---

## 5. Frontend walkthrough / 前端代码流程

### 5.1 Shared shell: `app/layout.tsx`

`generateMetadata()` derives the current host and protocol from trusted request headers, constructs an absolute preview-image URL, and returns title/icon/Open Graph/Twitter metadata. `RootLayout()` loads Geist fonts and renders every route inside the global HTML shell.

`generateMetadata()` 根据请求头生成站点地址和分享预览；`RootLayout()` 加载字体并包裹所有页面。

### 5.2 Main dashboard: `app/page.tsx`

`Home()` is a client component built around `useReducer(dashboardReducer, initialDashboardState)`.

Boot flow / 页面加载流程:

1. Start with `checkingRuntime`.
2. Call `getDashboardRuntime()` to read backend health and configured providers.
3. Read saved filters/search configuration from `localStorage`.
4. Install keyboard handling: `Cmd/Ctrl+K` focuses search; `Escape` closes overlays.
5. Derive map/feed/counter data with memoized selectors.

Search-button flow / 点击搜索按钮后的流程:

1. Dispatch `START_SEARCH` and clear the previous notice.
2. Recheck runtime if it was not ready.
3. Start a visual progress timer that dispatches `ADVANCE_SEARCH`.
4. If the backend and at least one provider are ready, call `runDashboardSearch()`.
5. Otherwise wait locally for a demo animation; no API record changes.
6. Dispatch `FINISH_SEARCH` on success or `FAIL_SEARCH` on error.
7. Show a notice that explicitly says whether the operation was `LIVE API` or `LOCAL DEMO`.

Even after a live run, the map and feed still display seeded data. The returned live counts appear only in the completion notice.

即使真实搜索完成，地图和信息流仍展示预置数据；真实返回数量只出现在完成提示中。

### 5.3 Dashboard API client: `lib/dashboardApi.ts`

`getDashboardRuntime()` performs parallel calls to:

- `GET /api/v1/health`
- `GET /api/v1/search-providers`

It returns one of four states:

- `checking`: initial UI state;
- `ready`: backend works and at least one provider is configured;
- `unconfigured`: backend works but provider list is empty;
- `offline`: health/provider calls failed.

`runDashboardSearch()` converts UI configuration into backend work:

1. Collect enabled continents and country overrides.
2. Convert display IDs to geographic names.
3. Build topics, industries, cadence, and a bounded query budget (`1..12`).
4. `POST /search-strategies/generate`.
5. Rank returned strategies by `priorityScore + valueScore`.
6. Run at most the top three sequentially using the first configured provider.
7. Return aggregate results, new-source count, document count, and run IDs.

The shared `apiRequest()` adds JSON headers, disables caching, applies a timeout, extracts FastAPI error details, and defensively converts snake_case keys to camelCase.

### 5.4 Dashboard state: `lib/dashboardState.ts`

This file is the dashboard's state machine.

- `DashboardState` contains navigation, selection, filters, local search configuration, progress, and overlay state.
- `DashboardAction` lists every allowed state transition.
- `dashboardReducer()` is the only place that translates actions into new state.
- One-time country searches are automatically disabled after `FINISH_SEARCH`.
- `getEffectiveCountryConfig()` applies a country override or inherits its continent settings.
- `getCountryMetrics()`, `getContinentMetrics()`, and `getGlobalMetrics()` derive deterministic demo metrics for the selected history wave.
- `selectFeed()` filters seeded events by geography, type, source, language, status, and time range.

这些指标选择器操作的是演示数据，不会查询后端数据库。

### 5.5 Dashboard components / 仪表盘组件

| File / 文件 | What it does / 功能 |
| --- | --- |
| `components/Map/WorldMap.tsx` | Loads `public/world-10m.json`, converts TopoJSON to GeoJSON, draws an SVG map, handles zoom/navigation/tooltips, and validates development mappings. |
| `components/Navigation/GeographyTree.tsx` | Shows continent/country hierarchy, inherited settings, per-country overrides, subnational selection, and one-time run controls. |
| `components/Navigation/SearchHistory.tsx` | Selects a seeded historical snapshot from `historyWaves`. |
| `components/Dashboard/IntelligencePanel.tsx` | Chooses global, continent, or country context and derives display metrics/rankings. |
| `components/Search/ControlPanels.tsx` | Provides filter form, regional search configuration, and local global-search results. |
| `components/Sources/SourceFeed.tsx` | Sorts, tabs, paginates, and opens seeded feed records. |
| `components/Sources/SourceDrawer.tsx` | Displays full details for a selected seeded source/event record. |

`WorldMap` fetches a static file from the frontend deployment, not a remote map API.

`WorldMap` 读取部署内的静态地图文件，不会调用外部地图服务。

### 5.6 Governance frontend / 治理前端

`components/Governance/GovernanceShell.tsx` supplies the shared top bar, sidebar navigation, data-source banners, section titles, and status pills for all governance pages.

`lib/governanceApi.ts` defines TypeScript contracts, demo fixtures, and one request wrapper. The wrapper:

1. Calls the backend with a 4.5-second timeout.
2. Returns `{ data, demo: false }` on success.
3. Returns a cloned fallback with `{ demo: true }` on failure.
4. Uses different messages for failed reads and failed mutations.
5. Converts response keys to camelCase.

Pages / 页面:

- `app/settings/page.tsx`: edits objective, focus, region/industry weights, source preferences, budgets, exploration ratio, auto-approval, and displays the server-owned retrieval mode. Live saves use `PUT /intelligence/configuration`; failed saves become a browser-only draft.
- `app/agents/page.tsx`: loads statuses, coverage gaps, recommendations, and recent decisions; sends a command; then allows approval/rejection of a returned proposal.
- `app/decisions/page.tsx`: filters/searches the decision audit timeline and performs bounded approval/rejection transitions.

Approval changes decision state only. Approval does not automatically execute a search, change priority weights, or enable crawling.

审批只改变决策状态，不会自动执行搜索、修改权重或开启爬虫。

### 5.7 Frontend data and geography helpers / 前端数据与地理工具

- `lib/mockData.ts`: hand-authored seeded continents, selected detailed countries, industries, companies, feed events, wave history, global metrics, and progress stages.
- `lib/worldCountriesLean.ts`: generated country reference data reduced to fields needed at runtime.
- `lib/geography.ts`: merges generated country metadata with detailed demo records, maps numeric geometry IDs, normalizes continent names, adds special display nodes, and validates mappings in development.
- `lib/subnationalRegions.ts`: small hand-authored region lists for countries with deeper demo configuration.

### 5.8 Styling and auth helper / 样式与认证辅助

- `app/globals.css`: color system and main dashboard layout; imports Tailwind and `interactive.css`.
- `app/interactive.css`: hover, focus, disabled, map-hit-target, and accessibility behavior.
- `app/governance.css`: separate responsive visual system for settings, agents, and decisions.
- `app/chatgpt-auth.ts`: server-only helper that reads trusted ChatGPT proxy headers and prevents open redirects. It is currently not imported by a route.

---

## 6. Backend composition and API / 后端组装与 API

### 6.1 `backend/app/main.py` is the composition root / 后端组装入口

`create_app()` accepts optional injected providers, probe clients, event extractor, and crawler. Production uses defaults; tests inject deterministic fakes. This is dependency injection: the route logic stays the same while external behavior can be replaced safely.

`create_app()` 可注入 provider、probe、事件提取器和 crawler；生产使用默认实现，测试使用离线 fake。

Important construction choices:

- Qualification and crawling share one `PerDomainRateLimiter` when defaults are used.
- The search-provider registry is built entirely from settings.
- The qualifier always exists, but API-only routes do not invoke it.
- FastAPI dependencies create one async database session per request.
- Exception handlers translate domain errors into stable HTTP statuses (`402`, `404`, `409`, `422`, `503`).

### 6.2 Route groups / API 路由分组

All product routes use the default prefix `/api/v1`.

| Group / 分组 | Endpoints / 接口 |
| --- | --- |
| Runtime | `GET /health`, `GET /search-providers` |
| Configuration | `GET/PUT /intelligence/configuration` |
| Agents | `GET /agents/status`, `POST /agents/command`, `GET /agents/coverage-gaps`, `GET /agents/recommendations`, `POST /agents/supervisor/evaluate` |
| Decisions | `GET /decisions`, `POST /decisions/{id}/approve`, `POST /decisions/{id}/reject` |
| Strategies | `POST /search-strategies/generate`, `GET /search-strategies`, `GET /search-strategies/next`, `POST /search-strategies/{id}/run`, `POST /agents/search-strategy/recommend` |
| Search feedback/logs | `POST /search-runs/{id}/feedback`, `GET /pipeline-runs/{id}/logs` |
| Discovery | `POST /discovery/search`, `POST /discovery/ingest` |
| Sources | `GET /sources`, `GET /sources/{id}`, `POST /sources/{id}/qualify`, `POST /sources/{id}/preflight`, `POST /sources/{id}/retrieve`, `GET /sources/{id}/history`, `PUT /sources/{id}/classification`, `GET /source-lists` |
| Scheduler | `POST /scheduler/run` |
| Documents/events | `GET /documents`, `GET /documents/{id}`, `POST /documents/{id}/extract`, `GET/POST /events` |

The direct discovery endpoints are useful for different situations:

- `/discovery/search` calls a configured provider and may charge a configured budget.
- `/discovery/ingest` accepts already obtained, documented search results and needs no provider network call.

### 6.3 Contracts: `backend/app/schemas.py` / 数据契约

Pydantic models validate all request and response boundaries.

- Enums prevent arbitrary retrieval/access/status values.
- `AnyHttpUrl` validates public-looking input shape before service logic applies stronger network policy.
- Field length/range bounds constrain payload size and numeric values.
- `ApiModel` accepts Python snake_case internally but serializes camelCase for the frontend.
- `EventCreate.source_documents` must contain at least one provenance document.

Schemas are API contracts; SQLAlchemy models are storage contracts. They intentionally have different jobs.

Pydantic schema 负责 API 校验，SQLAlchemy model 负责数据库结构，两者职责不同。

---

## 7. Search API flow / 搜索 API 流程

### 7.1 Provider layer: `backend/app/search/providers.py`

- `SearchProvider` is the minimal async interface.
- `HttpSearchProvider` is an abstract request/response base for custom adapters.
- `InMemorySearchProvider` is deterministic and performs no network calls.
- `ConfiguredJsonSearchProvider` maps a documented JSON API using environment configuration.
- `SearchProviderRegistry` resolves a provider by name and fails explicitly when zero or multiple unnamed choices exist.

The configured adapter requires HTTPS. It reads the credential from the named environment variable only when making a request; the secret is not persisted. `resultsPath` and field mappings translate vendor JSON into the common `SearchResult` model.

### 7.2 Strategy generation / 策略生成

`backend/app/services/search_strategy.py` is persistence-neutral:

- Cleans and deduplicates topic/geography/industry terms.
- Generates focused cross-product queries for exploitation.
- Generates broader dimension-reduced queries for exploration.
- Uses a default 70/30 exploitation/exploration allocation.
- Ranks exploitation by value/priority and exploration by how little it has run.

`backend/app/services/strategy_registry.py` adds persistence:

- Reuses an existing active query instead of creating a duplicate.
- Stores new `SearchStrategy` rows.
- Lists strategies and selects the next mixed batch.

### 7.3 Full strategy run / 完整策略执行

`POST /search-strategies/{strategy_id}/run` follows this sequence:

```mermaid
sequenceDiagram
    participant UI as Frontend
    participant Main as FastAPI main.py
    participant Gov as Governance/Budget
    participant P as Search Provider
    participant R as SourceRepository
    participant Q as Qualification
    participant Pipe as IntelligencePipeline
    participant DB as SQLAlchemy DB

    UI->>Main: run strategy
    Main->>Gov: ensure estimated budget is available
    Main->>Pipe: start SearchRun + log
    Main->>P: search(query, region, industry)
    P-->>Main: SearchResult[]
    Main->>Gov: record spend when cost > 0
    Main->>R: normalize URLs and ingest sources
    alt API_ONLY
        Main->>R: assign search_api without probes
    else API_AND_CRAWLER
        Main->>Q: qualify each source
        Main->>R: persist route and history
    end
    Main->>Pipe: create deduplicated API documents
    Pipe->>DB: commit run, logs, sources, documents
    Main-->>UI: run + sources + documents
```

Key details / 关键细节:

- At most 100 provider results are accepted per run.
- Transport and malformed-provider failures are logged with sanitized metadata and returned as `502`.
- URL normalization removes fragments, tracking parameters, default ports, and trailing-slash differences.
- Duplicate results collapse to one source and one document per canonical URL.
- API snippets get `evidence_level = discovery_signal` and are explicitly marked as unverified facts.
- `API_ONLY` calls `assign_api_only()` and never calls robots/access probes.

### 7.4 Documents, events, and feedback / 文档、事件与反馈

`backend/app/services/document_processing.py` converts provider-specific results into a retrieval-neutral payload.

`backend/app/services/pipeline.py` then:

- starts/completes/fails search runs;
- writes stage-by-stage `PipelineLog` rows;
- creates API or crawler documents;
- verifies event provenance documents exist;
- forces events backed by discovery signals to remain `candidate`;
- updates run value and source usefulness;
- invokes an optional `EventExtractor` adapter.

Search value is `relevant intelligence / cost`; when cost is zero, it equals the relevant count. Feedback also updates the parent strategy's running average value.

搜索价值通常为“相关情报数量 ÷ 成本”；成本为零时直接使用相关数量。

---

## 8. Crawler and compliance flow / 爬虫与合规流程

The crawler exists only in `API_AND_CRAWLER`. It is a bounded public-page retriever, not a bypass system.

爬虫仅在 `API_AND_CRAWLER` 模式启用，是受限的公开页面读取器，不是绕过系统。

### 8.1 Deterministic routing / 确定性路由

`backend/app/services/strategy.py` applies this decision table:

| robots | access | extractable | search result usable | Route / 路由 |
| --- | --- | --- | --- | --- |
| allowed or not found | public | yes | any | `crawler` |
| anything else | blocked/unavailable/not extractable | yes | `search_api` |
| no compliant public path | any | any | no | `inactive` |

An unknown robots state never selects the crawler. Missing robots (`404/410`) is represented separately as `not_found`.

robots 状态无法确认时绝不会选择 crawler；robots 文件不存在与读取失败是两种不同状态。

### 8.2 URL and HTTP safety / URL 与 HTTP 安全

`backend/app/services/security.py` (`PublicUrlGuard`) rejects:

- non-HTTP(S) schemes;
- credentials embedded in URLs;
- missing hostnames or malformed/nonstandard ports;
- private, loopback, reserved, or non-routable resolved addresses.

`backend/app/services/http_probe.py` (`SafeHttpProbeClient`) adds:

- a declared user agent;
- timeouts, response-size bounds, and redirect bounds;
- a `Range` request header;
- manual redirect handling;
- rejection of `Authorization`, proxy authorization, and cookies.

The guard runs before each outbound hop.

### 8.3 Qualification / 来源资格检查

`backend/app/services/qualification.py` checks one source in this order:

1. Fetch and parse same-origin `robots.txt`.
2. Stop before source content when robots is blocked or unknown.
3. Fetch the public target one redirect hop at a time.
4. Ensure every redirect remains same-origin and permitted by robots.
5. Classify access as public, restricted, or unavailable.
6. Detect login/CAPTCHA/paywall-style interstitials conservatively.
7. Decide whether content is extractable.
8. During full qualification, inspect public RSS/Atom, sitemap, and API hints.
9. Call the deterministic strategy decision function.

`qualify_and_retrieve()` returns the already bounded access response so the crawler can reuse it instead of creating a race-prone second fetch.

### 8.4 Crawler / 页面读取

`backend/app/services/crawler.py` provides:

- `PerDomainRateLimiter`: independent locks/timestamps per hostname;
- `RateLimitedProbeClient`: applies the limiter to every redirect hop;
- `CompliantCrawler`: enforces origin, page budget, qualification, and response rules;
- `CrawlValidator`: creates `If-None-Match` and `If-Modified-Since` headers;
- result dataclasses that distinguish retrieved pages from skipped targets.

For every target, the crawler:

1. Resolves relative URLs against the source URL.
2. Removes fragments, deduplicates, and rejects other origins.
3. Stops adding targets at the configured page budget.
4. Adds cached ETag/Last-Modified validators.
5. Re-qualifies the exact path immediately before retrieval.
6. Reuses the qualification response when possible.
7. Exposes a body only for a successful, changed, same-origin response.
8. Treats `304` as unchanged and stores no new body.

`main.py`'s `/sources/{id}/retrieve` route performs another mandatory preflight, updates validators, parses only limited metadata such as HTML title/date, stores a SHA-256 hash, and deliberately does **not** persist copied full-page content.

### 8.5 Registry and re-verification / 来源注册表与重新验证

`backend/app/services/registry.py` owns source records:

- canonicalizes URLs and deduplicates search results;
- creates conservative source profiles;
- applies qualification reports;
- writes `SourceHistory` only when the retrieval method changes;
- schedules the next qualification check;
- preserves sources when they fall back from crawler to API;
- calculates source usefulness from relevance, novelty, industry breadth, and geography breadth.

`backend/app/services/scheduler.py` re-qualifies due sources in a locked bounded batch. It never crawls or copies article content. One failing source is logged and does not stop the rest of the batch.

---

## 9. Governance flow / 治理流程

Most governance behavior lives in `backend/app/services/governance.py`. Its module-level rule is important: services may propose and approve work, but they do not secretly execute searches or mutate priorities as a side effect.

治理服务可以提出和审批工作，但不会在后台偷偷执行搜索或修改权重。

### 9.1 Configuration / 配置

`ConfigurationService` seeds, validates, reads, and atomically rewrites configuration aggregates.

Validation includes:

- enabled region weights total `100 ± 0.5`;
- enabled industry weights total `100 ± 0.5`;
- no duplicate names/providers;
- usage cannot exceed a monthly limit;
- total budget allocation cannot exceed 100%;
- exploration ratio stays between 0 and 1.

Child rows are replaced inside one transaction so old and new priority sets do not mix.

### 9.2 Budgets / 预算

`BudgetService`:

- reports limit, effective current usage, remaining amount, and usage percentage;
- resets effective usage when the calendar month changes;
- checks availability before paid work;
- records an auditable `BudgetLedger` charge;
- uses transactional updates so concurrent charges cannot overrun a limit.

The frontend's live dashboard currently sends `estimatedCost: 0`, so paid-budget enforcement matters when API callers submit a positive estimate.

### 9.3 Coverage, supervisor, and expansion / 覆盖、监督与扩展

- `CoverageService` compares configured target shares with exact case-insensitive tags on a bounded event sample.
- `SupervisorService` combines positive coverage gaps with budget status and writes a pending or automatically approved decision.
- `ExpansionService` creates bounded query suggestions only when an event spans at least two observed dimensions; it does not invent new facts.

### 9.4 Agent commands and decisions / Agent 命令与决策

`CommandInterpreter` recognizes explicit verbs such as set, increase, decrease, enable, and disable. It matches configured region/industry names and writes proposal actions. A plain information question creates no decision. An ambiguous increase/decrease becomes a documented 10-point assumption.

`AgentService` stores bounded context and decisions. Approval transitions are one-way from `pending` to `approved` or `rejected`; repeated/conflicting transitions return an error. The review itself does not apply the proposed action.

`GovernanceService` is a route-oriented facade that exposes these smaller services to `main.py`.

---

## 10. Databases and models / 数据库与模型

### 10.1 Authoritative product database / 权威产品数据库

`backend/app/database.py` creates an async engine for either:

- SQLite through `sqlite+aiosqlite` (zero-setup default), or
- PostgreSQL through `postgresql+asyncpg`.

`backend/app/models.py` is the real product schema:

| SQL table / 表 | Model / 模型 | Purpose / 用途 |
| --- | --- | --- |
| `source_registry` | `SourceRecord` | Source identity, discovery provenance, scores, qualification, current route, cache validators, and monitoring schedule. |
| `source_history` | `SourceHistory` | Append-only retrieval-method transitions. |
| `search_strategy` | `SearchStrategy` | Query dimensions, exploration flag, priority/value, cadence, and run count. |
| `search_run` | `SearchRun` | One provider execution, results, cost, feedback, value, and timestamps. |
| `pipeline_log` | `PipelineLog` | Observable stage/status/message/details entries. |
| `document` | `DocumentRecord` | Retrieval-neutral provenance records for API and crawler inputs. |
| `event` | `EventRecord` | Candidate multidimensional events linked to source documents by ID. |
| `intelligence_configuration` | `IntelligenceConfiguration` | Objective, focus, exploration, and supervisor policy. |
| `region_priority` | `RegionPriority` | Weighted enabled geographic targets. |
| `industry_priority` | `IndustryPriority` | Weighted enabled industry targets. |
| `source_preference` | `SourcePreference` | Priority by source type. |
| `retrieval_budget` | `RetrievalBudget` | Monthly provider limit, usage, priority, and allocation. |
| `budget_ledger` | `BudgetLedger` | Immutable-style spend audit entries. |
| `agent_context` | `AgentContext` | Bounded agent summaries, outcomes, and structured payloads. |
| `agent_decision` | `AgentDecision` | Reasoning, impact, cost, actions, status, and timestamp. |

IDs are UUID strings except the default configuration ID. JSON columns hold bounded lists/dictionaries. Database constraints enforce key route/status values and unique normalized source URLs.

### 10.2 Optional D1 path / 可选 D1 路径

- `db/index.ts` returns a typed Drizzle client for a Cloudflare binding named `DB`.
- `db/schema.ts` exports no tables by default.
- `drizzle.config.ts` points migration generation at that empty schema.
- `drizzle/meta/_journal.json` therefore has no migration entries.
- `.openai/hosting.json` currently sets both `d1` and `r2` to `null`.
- `examples/d1/` demonstrates a notes table and GET/POST route only as a reference.

Do not add intelligence tables to D1 unless the architecture is intentionally changed. Today, that would create two unsynchronized sources of truth.

除非明确调整架构，否则不要把情报表复制到 D1，否则会出现两个不同步的数据源。

---

## 11. Configuration reference / 配置参考

### 11.1 Frontend / 前端

| Setting | Default | Meaning / 含义 |
| --- | --- | --- |
| `NEXT_PUBLIC_SOURCE_INTEL_API_URL` | `http://127.0.0.1:8000` | Browser-visible FastAPI base URL. |

Because it starts with `NEXT_PUBLIC_`, this value is bundled for the browser and must not contain a secret.

### 11.2 Backend / 后端

All names below are prefixed with `SOURCE_INTEL_` in `backend/.env`.

| Setting suffix | Default | Meaning / 含义 |
| --- | --- | --- |
| `RETRIEVAL_MODE` | `API_ONLY` | `API_ONLY` or `API_AND_CRAWLER`; restart required after changing. |
| `DATABASE_URL` | local async SQLite | SQLAlchemy connection URL. |
| `USER_AGENT` | declared monitor identity | Sent on public probes. |
| `REQUEST_TIMEOUT_SECONDS` | `10` | HTTP timeout. |
| `MAX_REDIRECTS` | `5` | Maximum redirect hops. |
| `MAX_PROBE_BYTES` | `512000` | Qualification response bound. |
| `DEFAULT_CHECK_FREQUENCY_MINUTES` | `720` | Default source recheck interval. |
| `SCHEDULER_ENABLED` | `false` | Enable background re-qualification. |
| `SCHEDULER_INTERVAL_SECONDS` | `300` | Scheduler loop delay. |
| `SCHEDULER_BATCH_SIZE` | `25` | Maximum due sources per pass. |
| `CRAWLER_REQUEST_DELAY_SECONDS` | `2` | Minimum same-domain interval. |
| `CRAWLER_MAX_PAGES_PER_RUN` | `20` | Crawl page budget. |
| `CRAWLER_MAX_CONTENT_BYTES` | `2000000` | Crawler response bound. |
| `SEARCH_PROVIDER_CONFIGS` | `[]` | JSON array describing provider endpoints and mappings. |
| `CORS_ORIGINS` | local frontend origins | Browsers permitted to call the backend. |

Provider secrets use the separate environment variable named by each configuration's `apiKeyEnv`. Only the variable name belongs in provider JSON.

### 11.3 Build/runtime files / 构建与运行文件

- `package.json`: Node engine, scripts, dependencies.
- `backend/pyproject.toml`: Python dependencies and pytest settings.
- `vite.config.ts`: vinext/Cloudflare build, optional bindings, Codex sandbox polling.
- `next.config.ts`: currently minimal Next-compatible options.
- `tsconfig.json`: strict TypeScript, bundler resolution, `@/*` path alias.
- `eslint.config.mjs`: Next core-web-vitals and TypeScript lint rules.
- `postcss.config.mjs`: Tailwind PostCSS integration.
- `backend/compose.yaml`: optional local PostgreSQL 16 service.
- `build/sites-vite-plugin.ts`: copies hosting config and Drizzle migrations into the production bundle; removes only its stale output directory.

---

## 12. Tests / 测试说明

### 12.1 Commands / 命令

```bash
npm run backend:test   # Python backend suite
npm test               # production frontend build + Worker render smoke tests
npm run lint           # TypeScript/React static checks
```

### 12.2 Backend test safety / 后端测试安全

`backend/tests/conftest.py` installs an automatic socket/DNS guard for every backend test. Any unmocked external network attempt fails the test. `offline_mocks.py` supplies deterministic providers, probes, clocks, qualifiers, and crawlers.

所有后端测试默认禁止真实网络访问；需要通过 fake 或 `httpx.MockTransport` 注入响应。

### 12.3 Test-file map / 测试文件地图

| File / 文件 | Main coverage / 主要覆盖 |
| --- | --- |
| `test_api_modes.py` | API-only no-probe guarantee and crawler-mode method switching. |
| `test_crawler.py` | Per-domain limits, shared limiter, page budget, conditionals, scope denial. |
| `test_qualification.py` | Public qualification, blocked robots fallback, deterministic routing. |
| `test_offline_retrieval_compliance.py` | Robots variants, restriction interstitials, redirect policy, no auth headers, SSRF/URL guard, bounded failures. |
| `test_offline_fallback_cache_rate.py` | Route fallback without deletion, `304`, validator preservation, concurrency/rate behavior. |
| `test_search_provider_config.py` | Provider JSON mapping, credentials configuration, HTTPS requirement. |
| `test_search_strategy.py` | 70/30 allocation, ranking, backfill, deduplication, invalid ratios. |
| `test_document_processing.py` | Retrieval-neutral document conversion and stable hashes. |
| `test_pipeline_integration.py` | End-to-end observable API-only pipeline and governance. |
| `test_offline_storage_provenance_failures.py` | Sensitive-field storage boundaries, provenance, malformed/empty providers, duplicates, safe fallback. |
| `test_governance.py` | Weight validation, configuration CRUD, budgets/concurrency, coverage, supervisor, decisions, context, commands, recommendations. |
| `tests/rendered-html.test.mjs` | Imports the built Worker and confirms all four pages server-render with explicit demo/connection semantics. |

Tests should be read alongside implementation: they often provide the clearest executable explanation of a safety boundary.

测试是安全边界最清晰的可执行说明，建议与实现代码一起阅读。

---

## 13. Static, generated, local, and build artifacts / 静态、生成、本地与构建产物

### Source-controlled inputs / 应阅读的源码输入

- `public/world-10m.json`: detailed TopoJSON used by `WorldMap`.
- `public/world-110m.json`: lower-resolution world topology retained as a static asset/reference.
- `public/*.svg`: generic static icons and favicon.
- `public/og.png`: social sharing preview.
- `lib/worldCountriesLean.ts`: generated runtime country metadata; edit its generator/source process rather than hand-editing the long array when possible.
- `lib/mockData.ts`: hand-authored demo intelligence and history.
- `drizzle/meta/_journal.json`: generated Drizzle migration journal, currently empty.
- `package-lock.json`: generated dependency lockfile.

### Local/generated outputs / 不应作为业务源码阅读的本地产物

- `node_modules/`, `.next/`, `.vinext/`, `dist/`, `.wrangler/`
- `backend/.venv/`, `__pycache__/`, `.pytest_cache/`
- `tsconfig.tsbuildinfo`
- `backend/source_registry.db` and other local SQLite files
- `.env.local` and `backend/.env` (may contain local settings/secrets)

These outputs are ignored by `.gitignore`. Do not add comments directly to generated bundles, cache files, binary assets, database files, or lockfiles.

不要在生成 bundle、缓存、二进制资源、数据库文件或 lockfile 中手工添加注释。

---

## 14. Recommended reading order / 推荐阅读顺序

### Fast orientation, about 30 minutes / 快速理解（约 30 分钟）

1. `CODE_WALKTHROUGH.md` — keep this map open.
2. `package.json` and `backend/.env.example` — learn how the two processes start.
3. `app/page.tsx` — see the main browser flow.
4. `lib/dashboardApi.ts` — see where live work begins.
5. `backend/app/main.py` — follow the matching API route.
6. `backend/app/models.py` — see what persists.

### Search/API review / 搜索 API 审查

1. `backend/app/search/providers.py`
2. `backend/app/services/search_strategy.py`
3. `backend/app/services/strategy_registry.py`
4. `backend/app/services/registry.py`
5. `backend/app/services/document_processing.py`
6. `backend/app/services/pipeline.py`
7. `backend/tests/test_pipeline_integration.py`

### Crawler/compliance review / 爬虫与合规审查

1. `backend/app/services/strategy.py`
2. `backend/app/services/security.py`
3. `backend/app/services/http_probe.py`
4. `backend/app/services/qualification.py`
5. `backend/app/services/crawler.py`
6. `backend/app/services/scheduler.py`
7. `backend/tests/test_offline_retrieval_compliance.py`
8. `backend/tests/test_crawler.py`

### Governance review / 治理审查

1. `lib/governanceApi.ts`
2. `app/settings/page.tsx`
3. `app/agents/page.tsx`
4. `app/decisions/page.tsx`
5. `backend/app/schemas.py` governance contracts
6. `backend/app/services/governance.py`
7. `backend/tests/test_governance.py`

### Frontend visual review / 前端视觉与交互审查

1. `lib/mockData.ts` and `lib/dashboardState.ts`
2. `components/Map/WorldMap.tsx`
3. `components/Navigation/GeographyTree.tsx`
4. `components/Dashboard/IntelligencePanel.tsx`
5. `components/Sources/*` and `components/Search/*`
6. `app/globals.css`, `app/interactive.css`, `app/governance.css`

---

## 15. Practical trace exercises / 实用跟读练习

When learning the code, trace one concrete value instead of reading every line in isolation.

学习代码时，可以跟踪一个具体值的完整路径，而不是逐行孤立阅读。

### Exercise A: live dashboard search / 真实仪表盘搜索

Trace `frequency`:

```text
app/page.tsx
-> DashboardState.frequency
-> lib/dashboardApi.ts normalizeFrequency()
-> POST SearchStrategyGenerate.frequency
-> backend/app/schemas.py
-> SearchStrategyRegistry.generate()
-> search_strategy.frequency database column
```

### Exercise B: one discovered URL / 一个被发现的 URL

```text
ConfiguredJsonSearchProvider
-> SearchResult.url
-> SourceRepository.normalize_source_url()
-> SourceRecord.normalized_url
-> API_ONLY assignment OR qualification decision
-> DocumentRecord.url + source_id + evidence_level
```

### Exercise C: crawler preflight / 爬虫预检

```text
POST /sources/{id}/retrieve
-> requalify()
-> SourceQualificationEngine
-> PublicUrlGuard + SafeHttpProbeClient
-> decide_retrieval_strategy()
-> SourceRepository.apply_qualification()
-> CompliantCrawler.crawl()
-> metadata/hash-only crawler document
```

### Exercise D: agent command / Agent 命令

```text
app/agents/page.tsx
-> lib/governanceApi.ts sendAgentCommand()
-> POST /agents/command
-> CommandInterpreter.interpret()
-> AgentDecision(pending)
-> approve/reject endpoint
-> decision state changes; proposed action is still not executed
```

---

## 16. Small glossary / 小词汇表

- **Discovery signal / 发现信号**: a search result or snippet useful for finding a source, but not verified article evidence.
- **Source / 来源**: a canonical public URL plus identity, qualification, and usefulness metadata.
- **Retrieval method / 获取方式**: `search_api`, `crawler`, or `inactive` for a source.
- **Document / 文档**: the provider-neutral provenance record passed toward event extraction.
- **Event / 事件**: a structured candidate linked back to one or more document IDs.
- **Qualification / 资格检查**: robots, public access, extraction, and safety evaluation before crawler use.
- **Preflight / 预检**: the mandatory fresh qualification immediately before retrieval.
- **Exploration / 探索**: broader or under-tested queries.
- **Exploitation / 利用**: focused queries favored by known value and priority.
- **Governance decision / 治理决策**: an auditable proposal/status record, not automatic execution.
- **Fail closed / 失败关闭**: when safety cannot be verified, do not crawl; use a safe API route or become inactive.

If a runtime result seems surprising, first ask three questions: Which process produced it? Is the screen using live or seeded data? Which persistence model owns it? Those three answers usually identify the correct file quickly.

如果运行结果令人困惑，先问三个问题：它由哪个进程产生？界面显示的是真实还是预置数据？它属于哪个持久化模型？通常这三个答案就能快速定位代码。
