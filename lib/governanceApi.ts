/**
 * Typed governance API boundary plus labeled demo fixtures. Reads may fall back to cloned demo
 * data; failed mutations are also marked demo so callers never mistake local output for persistence.
 */
export type RetrievalMode = "API_ONLY" | "API_AND_CRAWLER";

export type RegionPriority = {
  region: string;
  weight: number;
  enabled: boolean;
};

export type IndustryPriority = {
  industry: string;
  weight: number;
  enabled: boolean;
};

export type SourcePreference = {
  sourceType: string;
  priority: number;
};

export type RetrievalBudget = {
  provider: string;
  monthlyLimit: number;
  currentUsage: number;
  priority: number;
  allocationPercent: number;
};

export type IntelligenceConfiguration = {
  id?: string;
  objectiveType: string;
  objective: string;
  focus: string[];
  regions: RegionPriority[];
  industries: IndustryPriority[];
  sourcePreferences: SourcePreference[];
  budgets: RetrievalBudget[];
  explorationRatio: number;
  supervisorAutoApprove: boolean;
  retrievalMode: RetrievalMode;
  createdAt?: string;
  updatedAt?: string;
};

export type AgentStatus = {
  agent: string;
  status: "active" | "waiting" | "review" | "offline" | string;
  currentTask: string;
};

export type CoverageGap = {
  dimension: string;
  name: string;
  targetPercent: number;
  actualPercent: number;
  gapPercent: number;
  recommendation: string;
};

export type ExpansionRecommendation = {
  sourceEventId: string;
  relatedAreas: string[];
  recommendedQueries: string[];
  reason: string;
};

export type AgentDecision = {
  id: string;
  agent: string;
  decision: string;
  reason: string;
  inputContext: Record<string, unknown>;
  expectedImpact: string;
  costImpact: number;
  approvalStatus: "pending" | "approved" | "rejected" | "auto-approved" | string;
  actions: Array<Record<string, unknown>>;
  timestamp: string;
};

export type AgentCommandResponse = {
  response: string;
  proposedDecision?: AgentDecision | null;
  requiresApproval: boolean;
};

export type ApiResult<T> = {
  data: T;
  demo: boolean;
  message?: string;
};

const API_BASE_URL = (
  process.env.NEXT_PUBLIC_SOURCE_INTEL_API_URL || "http://127.0.0.1:8000"
).replace(/\/$/, "");

const API_PREFIX = "/api/v1";

export const demoConfiguration: IntelligenceConfiguration = {
  id: "demo-default",
  objectiveType: "Market Expansion",
  objective:
    "Detect policy, supply-chain and investment signals that could change market-entry timing across strategic growth regions.",
  focus: ["Market entry", "Competitor movement", "Policy risk"],
  regions: [
    { region: "Asia", weight: 32, enabled: true },
    { region: "Europe", weight: 23, enabled: true },
    { region: "North America", weight: 18, enabled: true },
    { region: "Latin America", weight: 12, enabled: true },
    { region: "Middle East & Africa", weight: 10, enabled: true },
    { region: "Oceania", weight: 5, enabled: true },
  ],
  industries: [
    { industry: "Semiconductors", weight: 30, enabled: true },
    { industry: "Energy & Climate", weight: 25, enabled: true },
    { industry: "Artificial Intelligence", weight: 20, enabled: true },
    { industry: "Automotive", weight: 15, enabled: true },
    { industry: "Trade & Logistics", weight: 10, enabled: true },
  ],
  sourcePreferences: [
    { sourceType: "government", priority: 5 },
    { sourceType: "company", priority: 4 },
    { sourceType: "research", priority: 4 },
    { sourceType: "media", priority: 3 },
    { sourceType: "industry_association", priority: 2 },
  ],
  budgets: [
    {
      provider: "search_api",
      monthlyLimit: 1800,
      currentUsage: 680,
      priority: 5,
      allocationPercent: 38,
    },
    {
      provider: "translation",
      monthlyLimit: 900,
      currentUsage: 402,
      priority: 3,
      allocationPercent: 19,
    },
    {
      provider: "public_filings",
      monthlyLimit: 1200,
      currentUsage: 576,
      priority: 4,
      allocationPercent: 25,
    },
    {
      provider: "enrichment",
      monthlyLimit: 900,
      currentUsage: 378,
      priority: 2,
      allocationPercent: 18,
    },
  ],
  explorationRatio: 0.3,
  supervisorAutoApprove: false,
  retrievalMode: "API_ONLY",
  createdAt: "2026-07-17T08:00:00Z",
  updatedAt: "2026-08-02T03:42:00Z",
};

export const demoAgentStatuses: AgentStatus[] = [
  {
    agent: "Strategy Supervisor",
    status: "active",
    currentTask: "Balancing Asia policy coverage against remaining search budget",
  },
  {
    agent: "Source Discovery",
    status: "active",
    currentTask: "Qualifying 18 public-sector sources across Southeast Asia",
  },
  {
    agent: "Coverage Analyst",
    status: "review",
    currentTask: "Reviewing a 22-point gap in Portuguese-language coverage",
  },
  {
    agent: "Budget Guardian",
    status: "waiting",
    currentTask: "Awaiting approval for a $148 retrieval reallocation",
  },
];

export const demoCoverageGaps: CoverageGap[] = [
  {
    dimension: "Region",
    name: "Southeast Asia",
    targetPercent: 82,
    actualPercent: 61,
    gapPercent: 21,
    recommendation: "Add regulator and trade-ministry sources in Vietnam and Indonesia.",
  },
  {
    dimension: "Language",
    name: "Portuguese",
    targetPercent: 75,
    actualPercent: 53,
    gapPercent: 22,
    recommendation: "Expand Brazilian state-level policy and industry feeds.",
  },
  {
    dimension: "Industry",
    name: "Battery recycling",
    targetPercent: 70,
    actualPercent: 49,
    gapPercent: 21,
    recommendation: "Run an exploratory source-discovery wave across Europe and Brazil.",
  },
];

export const demoRecommendations: ExpansionRecommendation[] = [
  {
    sourceEventId: "evt-br-battery",
    relatedAreas: ["Brazil", "Battery recycling", "Local-content policy"],
    recommendedQueries: [
      "Brazil battery recycling tax credit public consultation",
      "Minas Gerais cell manufacturing incentive 2026",
    ],
    reason:
      "The draft decree links downstream incentives to recycling capacity, but current state-level source coverage is thin.",
  },
  {
    sourceEventId: "evt-jp-chip-2026",
    relatedAreas: ["Japan", "Advanced packaging", "Subsidy milestones"],
    recommendedQueries: [
      "Japan advanced packaging subsidy FY2027 eligibility",
      "Kyushu semiconductor supply chain resilience plan",
    ],
    reason:
      "A new eligibility annex creates a likely second-order signal for suppliers not named in the original release.",
  },
];

export const demoDecisions: AgentDecision[] = [
  {
    id: "dec-260802-01",
    agent: "Strategy Supervisor",
    decision: "Increase Southeast Asia discovery allocation from 12% to 18%",
    reason:
      "Vietnam and Indonesia remain below the configured public-sector coverage target while policy activity is accelerating.",
    inputContext: { coverageGap: 21, remainingBudget: 2764, objective: "Market Expansion" },
    expectedImpact: "+14 qualified sources and an estimated 9-point coverage lift",
    costImpact: 148,
    approvalStatus: "pending",
    actions: [{ type: "budget_reallocation" }, { type: "source_discovery" }],
    timestamp: "2026-08-02T06:18:00Z",
  },
  {
    id: "dec-260802-02",
    agent: "Coverage Analyst",
    decision: "Add Portuguese-language state regulator queries to the next wave",
    reason:
      "Brazilian federal sources are healthy, but state policy coverage is 22 points below target.",
    inputContext: { language: "Portuguese", region: "Brazil", gap: 22 },
    expectedImpact: "+8 state-level sources and faster local incentive detection",
    costImpact: 36,
    approvalStatus: "approved",
    actions: [{ type: "query_expansion" }],
    timestamp: "2026-08-02T05:42:00Z",
  },
  {
    id: "dec-260801-03",
    agent: "Budget Guardian",
    decision: "Throttle low-priority enrichment calls for seven days",
    reason:
      "Enrichment utilization was trending 19% above its monthly allocation without a matching relevance lift.",
    inputContext: { provider: "Enrichment", projectedOverage: 171 },
    expectedImpact: "$171 projected savings with less than 1% relevance impact",
    costImpact: -171,
    approvalStatus: "auto-approved",
    actions: [{ type: "provider_throttle" }],
    timestamp: "2026-08-01T19:08:00Z",
  },
  {
    id: "dec-260801-04",
    agent: "Source Discovery",
    decision: "Enable crawler retrieval for three restricted industry publications",
    reason:
      "Search snippets lacked sufficient detail and the sources appeared high-value for battery recycling coverage.",
    inputContext: { sources: 3, robotsStatus: "unknown" },
    expectedImpact: "Potential 6-point topic coverage lift",
    costImpact: 64,
    approvalStatus: "rejected",
    actions: [{ type: "retrieval_mode_change" }],
    timestamp: "2026-08-01T15:26:00Z",
  },
  {
    id: "dec-260731-05",
    agent: "Strategy Supervisor",
    decision: "Shift 5% of exploration toward advanced packaging signals",
    reason:
      "Japan's new subsidy guidance raised the probability of supplier-location announcements in Kyushu.",
    inputContext: { signalConfidence: 0.86, region: "Japan" },
    expectedImpact: "Earlier detection of supplier and investment announcements",
    costImpact: 42,
    approvalStatus: "approved",
    actions: [{ type: "topic_reweight" }],
    timestamp: "2026-07-31T10:12:00Z",
  },
];

async function request<T>(
  path: string,
  fallback: T,
  init?: RequestInit,
): Promise<ApiResult<T>> {
  // A short timeout keeps governance pages responsive when the optional backend is unavailable.
  const controller = new AbortController();
  const timeoutId = setTimeout(() => controller.abort(), 4500);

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

    if (!response.ok) {
      throw new Error(`Service returned ${response.status}`);
    }

    const payload = await response.json();
    const value = payload && typeof payload === "object" && "data" in payload
      ? payload.data
      : payload;

    return { data: normalizeKeys(value) as T, demo: false };
  } catch {
    const mutation = Boolean(init?.method && init.method.toUpperCase() !== "GET");
    // Clone fallbacks because pages edit returned objects and must not mutate shared fixtures.
    return {
      data: clone(fallback),
      demo: true,
      message: mutation
        ? "Backend mutation failed or is unavailable. Any result shown is local-only and was not persisted."
        : "Live governance service is unavailable. Showing labeled demo data.",
    };
  } finally {
    clearTimeout(timeoutId);
  }
}

export function getIntelligenceConfiguration() {
  return request<IntelligenceConfiguration>(
    "/intelligence/configuration",
    demoConfiguration,
  );
}

export function saveIntelligenceConfiguration(
  configuration: IntelligenceConfiguration,
) {
  return request<IntelligenceConfiguration>(
    "/intelligence/configuration",
    { ...configuration, updatedAt: new Date().toISOString() },
    {
      method: "PUT",
      body: JSON.stringify(configuration),
    },
  );
}

export function getAgentStatuses() {
  return request<AgentStatus[]>("/agents/status", []);
}

export function getCoverageGaps() {
  return request<CoverageGap[]>("/agents/coverage-gaps", []);
}

export function getExpansionRecommendations() {
  return request<ExpansionRecommendation[]>(
    "/agents/recommendations",
    [],
  );
}

export function sendAgentCommand(message: string) {
  return request<AgentCommandResponse>(
    "/agents/command",
    { response: "The live command service is unavailable. No demo decision was created.", proposedDecision: null, requiresApproval: false },
    {
      method: "POST",
      body: JSON.stringify({ message }),
    },
  );
}

export function getDecisions(approvalStatus = "all") {
  const query = approvalStatus === "all"
    ? ""
    : `?approval_status=${encodeURIComponent(approvalStatus)}`;
  return request<AgentDecision[]>(`/decisions${query}`, []);
}

export function updateDecisionApproval(
  decisionId: string,
  action: "approve" | "reject",
) {
  const existing = demoDecisions.find((decision) => decision.id === decisionId);
  const fallback: AgentDecision = {
    ...(existing || demoDecisions[0]),
    id: decisionId,
    approvalStatus: action === "approve" ? "approved" : "rejected",
  };
  return request<AgentDecision>(`/decisions/${decisionId}/${action}`, fallback, {
    method: "POST",
  });
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T;
}

function normalizeKeys(value: unknown): unknown {
  // Recursively adapt backend snake_case keys to the camelCase public types above.
  if (Array.isArray(value)) return value.map(normalizeKeys);
  if (!value || typeof value !== "object") return value;

  return Object.fromEntries(
    Object.entries(value as Record<string, unknown>).map(([key, nested]) => [
      key.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase()),
      normalizeKeys(nested),
    ]),
  );
}
