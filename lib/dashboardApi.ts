/**
 * Browser-side adapter for dashboard search execution. It translates UI configuration into
 * backend strategy requests, normalizes API field names, and never substitutes demo results.
 */
import type { CountrySearchConfiguration, SearchConfiguration } from "./dashboardState";
import { continents } from "./mockData";
import { geometryCountryById } from "./geography";
import { getSubnationalRegions } from "./subnationalRegions";

export type DashboardRuntimeState = "checking" | "ready" | "unconfigured" | "offline";

export type DashboardRuntime = {
  state: DashboardRuntimeState;
  retrievalMode: "API_ONLY" | "API_AND_CRAWLER" | "unknown";
  providers: string[];
  message: string;
};

export type DashboardSearchInput = {
  configuration: SearchConfiguration;
  frequency: string;
  countryOverride?: {
    countryId: string;
    config: CountrySearchConfiguration;
  };
};

export type SearchWaveSummary = {
  provider: string;
  strategiesRun: number;
  results: number;
  newSources: number;
  documents: number;
  runIds: string[];
};

type HealthResponse = {
  status: string;
  retrievalMode: "API_ONLY" | "API_AND_CRAWLER";
};

type ProviderRead = { name: string };

export type SearchStrategy = {
  id: string;
  query: string;
  priorityScore: number;
  valueScore: number;
};

export type SearchCandidateDocument = {
  id: string;
  title: string;
  url: string;
  snippet?: string;
  publishedDate?: string;
};

export type StrategyRunResponse = {
  run: {
    id: string;
    resultsCount: number;
    newSources: number;
  };
  sources: Array<{ id: string; name: string; domain: string; url: string }>;
  documents: SearchCandidateDocument[];
};

export type LiveSource = {
  id: string;
  name: string;
  domain: string;
  url: string;
  country?: string;
  continent?: string;
  language?: string;
  sourceType: string;
  discoveryProvider?: string;
  sourceConfidence?: number;
  reliabilityScore: number;
  status: string;
  industryFocus: string[];
  createdAt: string;
  updatedAt: string;
};

export type LiveSearchRun = {
  id: string;
  strategyId?: string;
  query: string;
  provider: string;
  resultsCount: number;
  newSources: number;
  startedAt: string;
  completedAt?: string;
};

export type LiveSearchStrategy = SearchStrategy & {
  topic: string;
  geographies: string[];
  industries: string[];
  frequency: string;
  active: boolean;
  runCount: number;
  createdAt: string;
  updatedAt: string;
};

export type LiveAgentStatus = {
  agent: string;
  status: string;
  currentTask: string;
};

export type LiveDecision = {
  id: string;
  agent: string;
  decision: string;
  reason: string;
  approvalStatus: string;
  timestamp: string;
};

export type LiveDashboardSnapshot = {
  sources: LiveSource[];
  runs: LiveSearchRun[];
  strategies: LiveSearchStrategy[];
  agents: LiveAgentStatus[];
  decisions: LiveDecision[];
  loadedAt: string;
};

export type AgentActivityInput = {
  agent: string;
  status: string;
  currentTask: string;
  outcome?: string;
  payload?: Record<string, unknown>;
  decision?: string;
  reason?: string;
  expectedImpact?: string;
  actions?: Array<Record<string, unknown>>;
  decisionApprovalStatus?: "pending" | "approved" | "auto-approved";
};

const API_BASE_URL = (
  process.env.NEXT_PUBLIC_SOURCE_INTEL_API_URL || "http://127.0.0.1:8000"
).replace(/\/$/, "");

const API_PREFIX = "/api/v1";

export class DashboardApiError extends Error {
  constructor(message: string, readonly status?: number) {
    super(message);
    this.name = "DashboardApiError";
  }
}

export async function getDashboardRuntime(): Promise<DashboardRuntime> {
  try {
    // Health and provider availability are both required before the dashboard enables live search.
    const [health, providers] = await Promise.all([
      apiRequest<HealthResponse>("/health", undefined, 4_500),
      apiRequest<ProviderRead[]>("/search-providers", undefined, 4_500),
    ]);
    const names = providers.map((provider) => provider.name);
    if (!names.length) {
      return {
        state: "unconfigured",
        retrievalMode: health.retrievalMode,
        providers: [],
        message: "Backend connected, but no search API provider is configured.",
      };
    }
    return {
      state: "ready",
      retrievalMode: health.retrievalMode,
      providers: names,
      message: `${names.length} search provider${names.length === 1 ? "" : "s"} ready in ${health.retrievalMode} mode.`,
    };
  } catch (error) {
    return {
      state: "offline",
      retrievalMode: "unknown",
      providers: [],
      message: error instanceof Error
        ? `Backend unavailable: ${error.message}`
        : "Backend unavailable. Search waves run as a local demo only.",
    };
  }
}

export async function getLiveDashboardSnapshot(): Promise<LiveDashboardSnapshot> {
  const [sources, runs, strategies, agents, decisions] = await Promise.all([
    apiRequest<LiveSource[]>("/sources?limit=1000"),
    apiRequest<LiveSearchRun[]>("/search-runs?limit=500"),
    apiRequest<LiveSearchStrategy[]>("/search-strategies?limit=1000"),
    apiRequest<LiveAgentStatus[]>("/agents/status"),
    apiRequest<LiveDecision[]>("/decisions?limit=500"),
  ]);
  return { sources, runs, strategies, agents, decisions, loadedAt: new Date().toISOString() };
}

export async function recordAgentActivity(input: AgentActivityInput): Promise<void> {
  await apiRequest("/agents/activity", {
    method: "POST",
    body: JSON.stringify({
      agent: input.agent,
      status: input.status,
      currentTask: input.currentTask,
      outcome: input.outcome,
      payload: input.payload || {},
      decision: input.decision,
      reason: input.reason,
      expectedImpact: input.expectedImpact,
      actions: input.actions || [],
      decisionApprovalStatus: input.decisionApprovalStatus,
    }),
  });
}

export async function runDashboardSearch(
  input: DashboardSearchInput,
  runtime?: DashboardRuntime,
): Promise<SearchWaveSummary> {
  const currentRuntime = runtime?.state === "ready" ? runtime : await getDashboardRuntime();
  if (currentRuntime.state !== "ready" || !currentRuntime.providers.length) {
    throw new DashboardApiError(currentRuntime.message);
  }

  const enabledRegionRecords = continents
    .map((continent) => ({ continent, config: input.configuration.regions[continent.id] }))
    .filter((entry) => entry.config?.enabled)
    .sort((a, b) => modeWeight(b.config.mode) - modeWeight(a.config.mode));
  const enabledRegions = enabledRegionRecords.map((entry) => entry.continent.name);
  const enabledCountries = Object.entries(input.configuration.countries)
    .filter(([, config]) => config.enabled)
    .map(([countryId]) => geometryCountryById.get(countryId)?.name)
    .filter((value): value is string => Boolean(value));
  const overrideCountry = input.countryOverride
    ? geometryCountryById.get(input.countryOverride.countryId)
    : undefined;
  // A direct country action is intentionally isolated from the global enabled
  // set. Its selected subdivisions and safe label-only scopes become explicit
  // strategy geographies instead of silently launching the entire world plan.
  const overrideGeographies = input.countryOverride && overrideCountry
    ? [
        overrideCountry.name,
        ...getSubnationalRegions(input.countryOverride.countryId)
          .filter((region) => region.id !== "national" && input.countryOverride?.config.regionIds.includes(region.id))
          .map((region) => `${region.name}, ${overrideCountry.name}`),
        ...input.countryOverride.config.customScopes.map((scope) => `${scope.name}, ${overrideCountry.name}`),
      ]
    : [];
  const geographies = Array.from(new Set(input.countryOverride
    ? overrideGeographies
    : [...enabledRegions, ...enabledCountries]));
  const topics = input.configuration.topicPriorities.length
    ? input.configuration.topicPriorities
    : ["Global intelligence monitoring"];
  const subnational = input.countryOverride
    ? input.countryOverride.config.scope === "regions"
    : enabledRegionRecords.some((entry) => entry.config.provinceSearch);
  const industryTopics = topics.filter((topic) => !["Regulation", "Policy"].includes(topic));
  const queryBudget = Math.max(1, Math.min(12, input.countryOverride
    ? modeWeight(input.countryOverride.config.mode)
    : enabledRegionRecords.reduce(
        (total, entry) => total + modeWeight(entry.config.mode),
        0,
      )));

  const strategies = await apiRequest<SearchStrategy[]>("/search-strategies/generate", {
    method: "POST",
    body: JSON.stringify({
      topic: `${topics.join(" · ")}${subnational ? " · subnational monitoring" : ""}`.slice(0, 300),
      geographies,
      industries: industryTopics,
      frequency: normalizeFrequency(input.countryOverride?.config.frequency ?? input.frequency),
      maxQueries: queryBudget,
    }),
  });
  if (!strategies.length) {
    throw new DashboardApiError("The backend generated no runnable search strategies.");
  }

  // Run only the three highest combined-value strategies to bound one manual dashboard action.
  const selected = [...strategies]
    .sort((a, b) => (b.priorityScore + b.valueScore) - (a.priorityScore + a.valueScore))
    .slice(0, 3);
  const provider = currentRuntime.providers[0];
  const completed: StrategyRunResponse[] = [];
  for (const strategy of selected) {
    completed.push(await apiRequest<StrategyRunResponse>(`/search-strategies/${encodeURIComponent(strategy.id)}/run`, {
      method: "POST",
      body: JSON.stringify({ provider, estimatedCost: 0, extractEvents: false }),
    }));
  }

  return {
    provider,
    strategiesRun: completed.length,
    results: completed.reduce((total, item) => total + item.run.resultsCount, 0),
    newSources: completed.reduce((total, item) => total + item.run.newSources, 0),
    documents: completed.reduce((total, item) => total + item.documents.length, 0),
    runIds: completed.map((item) => item.run.id),
  };
}

export async function generateSearchStrategies(input: {
  topic: string;
  geographies: string[];
  industries?: string[];
  frequency: string;
  maxQueries?: number;
}): Promise<SearchStrategy[]> {
  return apiRequest<SearchStrategy[]>("/search-strategies/generate", {
    method: "POST",
    body: JSON.stringify({
      topic: input.topic,
      geographies: input.geographies,
      industries: input.industries || [],
      frequency: normalizeFrequency(input.frequency),
      maxQueries: input.maxQueries ?? 1,
    }),
  });
}

export async function runSearchStrategy(
  strategyId: string,
  provider: string,
  geography?: { country?: string; continent?: string },
): Promise<StrategyRunResponse> {
  return apiRequest<StrategyRunResponse>(
    `/search-strategies/${encodeURIComponent(strategyId)}/run`,
    {
      method: "POST",
      body: JSON.stringify({
        provider,
        estimatedCost: 0,
        extractEvents: false,
        country: geography?.country,
        continent: geography?.continent,
      }),
    },
    120_000,
  );
}

async function apiRequest<T>(path: string, init?: RequestInit, timeoutMs = 30_000): Promise<T> {
  // Every request is uncached, abortable, and translated into a consistent dashboard error type.
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);
  try {
    const response = await fetch(`${API_BASE_URL}${API_PREFIX}${path}`, {
      ...init,
      cache: "no-store",
      headers: {
        Accept: "application/json",
        ...(init?.body ? { "Content-Type": "application/json" } : {}),
        ...init?.headers,
      },
      signal: controller.signal,
    });
    const payload = await response.json().catch(() => undefined);
    if (!response.ok) {
      const detail = extractDetail(payload);
      throw new DashboardApiError(detail || `Service returned ${response.status}`, response.status);
    }
    return normalizeKeys(payload) as T;
  } catch (error) {
    if (error instanceof DashboardApiError) throw error;
    if (error instanceof DOMException && error.name === "AbortError") {
      throw new DashboardApiError("Search request timed out.");
    }
    throw new DashboardApiError(error instanceof Error ? error.message : "Search service request failed.");
  } finally {
    window.clearTimeout(timeoutId);
  }
}

function normalizeFrequency(value: string) {
  return value.toLowerCase().replace(/^every\s+/, "every-").replace(/\s+/g, "-");
}

function modeWeight(mode: string) {
  return mode === "full" ? 3 : mode === "standard" ? 2 : mode === "lightweight" ? 1 : 0;
}

function extractDetail(payload: unknown): string | undefined {
  if (!payload || typeof payload !== "object" || !("detail" in payload)) return undefined;
  const detail = (payload as { detail: unknown }).detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object" && "message" in detail) {
    return String((detail as { message: unknown }).message);
  }
  return undefined;
}

function normalizeKeys(value: unknown): unknown {
  // The Python API emits snake_case while frontend contracts use camelCase recursively.
  if (Array.isArray(value)) return value.map(normalizeKeys);
  if (!value || typeof value !== "object") return value;
  return Object.fromEntries(Object.entries(value as Record<string, unknown>).map(([key, nested]) => [
    key.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase()),
    normalizeKeys(nested),
  ]));
}
