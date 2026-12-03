/** Independent functional agents for a country-by-country business-news wave. */
import {
  generateSearchStrategies,
  recordAgentActivity,
  runSearchStrategy,
  type DashboardRuntime,
  type SearchCandidateDocument,
  type StrategyRunResponse,
} from "./dashboardApi";
import type {
  CountrySearchConfiguration,
  SearchConfiguration,
} from "./dashboardState";
import { geometryCountries, geometryCountryById } from "./geography";
import { continents } from "./mockData";

export type CountrySearchPhase =
  | "queued"
  | "searching"
  | "reviewing"
  | "deepening"
  | "completed"
  | "failed";

export type ReviewDecision = {
  action: "deepen" | "monitor";
  reason: string;
  candidate?: SearchCandidateDocument;
  followUpQuery?: string;
};

export type ReviewedCandidate = SearchCandidateDocument & {
  quality: "official" | "trusted" | "secondary";
  geography: "matched" | "ambiguous" | "mismatched";
  freshness: "dated" | "current-year" | "undated" | "stale";
  materialSignals: string[];
};

export type CountrySearchProgress = {
  countryId: string;
  countryName: string;
  phase: CountrySearchPhase;
  baseQuery: string;
  results: number;
  newSources: number;
  duplicatesSkipped: number;
  candidates: ReviewedCandidate[];
  followUpCandidates: ReviewedCandidate[];
  decision?: ReviewDecision;
  runIds: string[];
  attempts: Array<{
    agent: string;
    action: string;
    query?: string;
    timestamp: string;
  }>;
  error?: string;
};

export type CountryWaveSummary = {
  provider: string;
  countries: CountrySearchProgress[];
  strategiesRun: number;
  results: number;
  newSources: number;
  documents: number;
  runIds: string[];
};

export type CountryWaveInput = {
  configuration: SearchConfiguration;
  frequency: string;
  runtime: DashboardRuntime;
  countryOverride?: { countryId: string; config: CountrySearchConfiguration };
  scopeCountryIds?: string[];
  concurrency?: number;
  onProgress?: (progress: CountrySearchProgress[]) => void;
};

type CountryTarget = {
  countryId: string;
  countryName: string;
  config: CountrySearchConfiguration;
};

function cloned(progress: CountrySearchProgress[]) {
  return progress.map((item) => ({
    ...item,
    candidates: [...item.candidates],
    followUpCandidates: [...item.followUpCandidates],
    runIds: [...item.runIds],
    attempts: item.attempts.map((attempt) => ({ ...attempt })),
  }));
}

async function observe(input: Parameters<typeof recordAgentActivity>[0]) {
  try {
    await recordAgentActivity(input);
  } catch {
    // Observability must never make an otherwise valid country search fail.
  }
}

function attempt(
  progress: CountrySearchProgress,
  agent: string,
  action: string,
  query?: string,
) {
  progress.attempts.push({ agent, action, query, timestamp: new Date().toISOString() });
}

function distinctCandidates(candidates: SearchCandidateDocument[]) {
  const seen = new Set<string>();
  return candidates.filter((candidate) => {
    const key = candidate.title.trim().toLowerCase();
    if (!key || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}

function canonicalCandidateKey(candidate: SearchCandidateDocument) {
  try {
    const url = new URL(candidate.url);
    for (const key of [...url.searchParams.keys()]) {
      if (key.toLowerCase().startsWith("utm_") || ["ref", "source", "fbclid", "gclid"].includes(key.toLowerCase())) {
        url.searchParams.delete(key);
      }
    }
    url.hash = "";
    return `${url.origin}${url.pathname.replace(/\/$/, "")}${url.search}`.toLowerCase();
  } catch {
    return candidate.title.trim().toLowerCase();
  }
}

const globallyTrustedDomains = [
  "reuters.com", "apnews.com", "bloomberg.com", "ft.com", "cnbc.com",
  "wsj.com", "economist.com", "bbc.com", "bbc.co.uk", "nikkei.com",
];

const countryTrustedDomains: Record<string, string[]> = {
  "United States": ["nytimes.com", "washingtonpost.com", "sec.gov", "federalreserve.gov", "commerce.gov", "whitehouse.gov"],
  "China": ["caixin.com", "yicai.com", "stcn.com", "cnstock.com", "gov.cn", "pbc.gov.cn", "csrc.gov.cn"],
  "United Kingdom": ["theguardian.com", "gov.uk", "bankofengland.co.uk"],
  "Germany": ["handelsblatt.com", "bund.de", "bundesbank.de"],
  "France": ["lesechos.fr", "lemonde.fr", "gouv.fr", "banque-france.fr"],
  "Japan": ["japantimes.co.jp", "nhk.or.jp", "go.jp", "boj.or.jp"],
  "India": ["economictimes.indiatimes.com", "business-standard.com", "rbi.org.in", "gov.in"],
  "Australia": ["afr.com", "abc.net.au", "rba.gov.au", "gov.au"],
  "Canada": ["theglobeandmail.com", "cbc.ca", "bankofcanada.ca", "gc.ca"],
  "Singapore": ["straitstimes.com", "businesstimes.com.sg", "mas.gov.sg", "gov.sg"],
};

const countryDomainSuffixes: Record<string, string[]> = {
  "Anguilla": ["ai"], "Antigua and Barbuda": ["ag"], "Aruba": ["aw"],
  "Bahamas": ["bs"], "Barbados": ["bb"], "Belize": ["bz"], "Bermuda": ["bm"],
  "British Virgin Islands": ["vg"], "Canada": ["ca"], "Cayman Islands": ["ky"],
  "Costa Rica": ["cr"], "Cuba": ["cu"], "Curaçao": ["cw"], "Dominica": ["dm"],
  "Dominican Republic": ["do"], "Grenada": ["gd"], "Guatemala": ["gt"],
  "Haiti": ["ht"], "Honduras": ["hn"], "Jamaica": ["jm"], "Mexico": ["mx"],
  "Nicaragua": ["ni"], "Panama": ["pa"], "Puerto Rico": ["pr"],
  "Saint Kitts and Nevis": ["kn"], "Saint Lucia": ["lc"],
  "Saint Vincent and the Grenadines": ["vc"], "Sint Maarten": ["sx"],
  "Trinidad and Tobago": ["tt"], "Turks and Caicos Islands": ["tc"],
  "United States Virgin Islands": ["vi"],
};

const countryAliases: Record<string, string[]> = {
  "Anguilla": ["安圭拉"], "Bahamas": ["巴哈马"], "Belize": ["伯利兹"],
  "Costa Rica": ["哥斯达黎加"], "Cuba": ["古巴"], "Curaçao": ["curacao", "库拉索"],
  "Dominica": ["多米尼克"], "Dominican Republic": ["多米尼加"],
  "Grenada": ["格林纳达"], "Guatemala": ["危地马拉"], "Haiti": ["海地"],
  "Jamaica": ["牙买加"], "Nicaragua": ["尼加拉瓜"],
  "Saint Martin": ["圣马丁"], "United States Virgin Islands": ["u.s. virgin islands", "usvi"],
  "British Virgin Islands": ["bvi"],
};

const genericTitles = /^(home|news|latest news|press releases?|government|about|overview|events?|publications?|welcome|country profile)$/i;

function normalizedText(value: string) {
  return value.normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
}

function countryTerms(countryName: string) {
  return [countryName, ...(countryAliases[countryName] || [])].map(normalizedText);
}

function domainSupportsCountry(countryName: string, hostname: string) {
  const suffixMatch = (countryDomainSuffixes[countryName] || []).some(
    (suffix) => hostname.endsWith(`.${suffix}`),
  );
  const trustedMatch = (countryTrustedDomains[countryName] || []).some(
    (domain) => hostMatches(hostname, domain),
  );
  return suffixMatch || trustedMatch;
}

function geographyAssessment(countryName: string, candidate: SearchCandidateDocument) {
  const hostname = new URL(candidate.url).hostname.toLowerCase().replace(/^www\./, "");
  const evidence = normalizedText(`${candidate.title} ${hostname} ${new URL(candidate.url).pathname}`);
  if (countryTerms(countryName).some((term) => term && evidence.includes(term))) return "matched" as const;
  if (domainSupportsCountry(countryName, hostname)) return "matched" as const;
  const namesAnotherCountry = geometryCountries.some(
    (country) => country.name !== countryName
      && countryTerms(country.name).some((term) => term.length >= 4 && evidence.includes(term)),
  );
  return namesAnotherCountry ? "mismatched" as const : "ambiguous" as const;
}

function freshnessAssessment(candidate: SearchCandidateDocument) {
  const now = new Date();
  if (candidate.publishedDate) {
    const published = new Date(candidate.publishedDate);
    if (!Number.isNaN(published.getTime())) {
      const ageDays = (now.getTime() - published.getTime()) / 86_400_000;
      return ageDays > 370 ? "stale" as const : "dated" as const;
    }
  }
  const currentYear = String(now.getUTCFullYear());
  return `${candidate.title} ${candidate.url}`.includes(currentYear)
    ? "current-year" as const
    : "undated" as const;
}

function hostMatches(hostname: string, domain: string) {
  return hostname === domain || hostname.endsWith(`.${domain}`);
}

/** Source Quality Agent: labels provenance; it never launches or changes a query. */
export const SourceQualityAgent = {
  assess(countryName: string, candidates: SearchCandidateDocument[], seen?: Set<string>): ReviewedCandidate[] {
    const trusted = [...globallyTrustedDomains, ...(countryTrustedDomains[countryName] || [])];
    return distinctCandidates(candidates).filter((candidate) => {
      const key = canonicalCandidateKey(candidate);
      if (seen?.has(key)) return false;
      seen?.add(key);
      return true;
    }).map((candidate) => {
      const hostname = new URL(candidate.url).hostname.toLowerCase().replace(/^www\./, "");
      const official = /(^|\.)gov\.|\.gov$|\.gov\.[a-z]{2}$|\.europa\.eu$/.test(hostname)
        || ["sec.gov", "federalreserve.gov", "bankofengland.co.uk", "bundesbank.de", "boj.or.jp", "rbi.org.in", "mas.gov.sg"].some((domain) => hostMatches(hostname, domain));
      const quality = official
        ? "official"
        : trusted.some((domain) => hostMatches(hostname, domain))
          ? "trusted"
          : "secondary";
      return {
        ...candidate,
        quality,
        geography: geographyAssessment(countryName, candidate),
        freshness: freshnessAssessment(candidate),
        materialSignals: matchedMaterialSignals(candidate.title),
      };
    });
  },
};

function effectiveConfig(
  configuration: SearchConfiguration,
  countryId: string,
): CountrySearchConfiguration | undefined {
  const country = geometryCountryById.get(countryId);
  if (!country) return undefined;
  const override = configuration.countries[countryId];
  if (override) return { ...override, inDefaultMapping: Boolean(override.inDefaultMapping) };
  const continent = continents.find((item) => item.name === country.continent);
  const region = continent && configuration.regions[continent.id];
  if (!region) return undefined;
  return {
    enabled: region.enabled,
    mode: region.mode,
    frequency: region.frequency,
    scope: "national",
    regionIds: ["national"],
    customScopes: [],
    runPolicy: "recurring",
    inDefaultMapping: false,
  };
}

/** Mapping Agent: resolves an explicit map scope or the saved routine mapping. */
export const MappingAgent = {
  resolve(input: CountryWaveInput): CountryTarget[] {
    if (input.countryOverride) {
      const country = geometryCountryById.get(input.countryOverride.countryId);
      return country && input.countryOverride.config.enabled
        ? [{
            countryId: country.id,
            countryName: country.name,
            config: input.countryOverride.config,
          }]
        : [];
    }

    const scopedIds = input.scopeCountryIds?.length
      ? new Set(input.scopeCountryIds)
      : undefined;
    const mappedIds = Object.entries(input.configuration.countries)
      .filter(([, config]) => config.inDefaultMapping && config.enabled)
      .map(([countryId]) => countryId);
    const candidateIds = scopedIds ? [...scopedIds] : mappedIds;

    return candidateIds.flatMap((countryId) => {
      if (scopedIds && !scopedIds.has(countryId)) return [];
      const country = geometryCountryById.get(countryId);
      const config = effectiveConfig(input.configuration, countryId);
      return country && config?.enabled
        ? [{ countryId, countryName: country.name, config }]
        : [];
    });
  },
};

/** Discovery Agent: persists and executes one country-level business-news strategy. */
export function buildDiscoveryTopic(searchBrief = "") {
  const direction = searchBrief.trim().slice(0, 600);
  return [
    "Latest business news from target-country publishers, Reuters, official regulators and company newsrooms",
    direction ? `Operator direction for this wave: ${direction}` : "",
  ].filter(Boolean).join(". ").slice(0, 300);
}

export const DiscoveryAgent = {
  async run(target: CountryTarget, provider: string, searchBrief = ""): Promise<{
    query: string;
    response: StrategyRunResponse;
  }> {
    const strategies = await generateSearchStrategies({
      topic: buildDiscoveryTopic(searchBrief),
      geographies: [target.countryName],
      frequency: target.config.frequency,
      maxQueries: 1,
    });
    if (!strategies.length) throw new Error("No country discovery strategy was generated.");
    const strategy = strategies[0];
    const continent = geometryCountryById.get(target.countryId)?.continent;
    return {
      query: strategy.query,
      response: await runSearchStrategy(strategy.id, provider, {
        country: target.countryName,
        continent,
      }),
    };
  },
};

const materialSignals = [
  "acquisition", "merger", "investment", "funding", "factory", "plant",
  "expansion", "earnings", "bankruptcy", "regulation", "tariff", "sanction",
  "export", "supply chain", "recall", "joint venture", "ipo", "layoff",
  "收购", "并购", "投资", "融资", "工厂", "扩建", "财报", "破产", "监管",
  "关税", "制裁", "出口", "供应链", "召回", "合资", "上市", "裁员",
  "bond", "tender", "contract", "permit", "tax", "budget", "gdp",
  "economic growth", "interest rate", "trade agreement", "policy", "law",
  "rule", "launch", "approval", "license", "subsidy", "grant",
  "债券", "招标", "合同", "许可", "税", "预算", "经济增长", "利率",
  "贸易协定", "政策", "法规", "规则", "补贴", "拨款", "新规", "条例",
  "协议", "赤字", "关停", "关闭", "合作",
];

function matchedMaterialSignals(title: string) {
  const normalized = title.toLowerCase();
  return materialSignals.filter((signal) => {
    if (/[^\x00-\x7f]/.test(signal) || signal.includes(" ")) {
      return normalized.includes(signal);
    }
    return new RegExp(`\\b${signal.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\b`, "i").test(normalized);
  });
}

function candidateScore(candidate: ReviewedCandidate) {
  const signalScore = Math.min(5, candidate.materialSignals.length * 3);
  const url = candidate.url.toLowerCase();
  const authorityBonus = candidate.quality === "official" ? 1.5 : candidate.quality === "trusted" ? 1 : 0;
  const geographyScore = candidate.geography === "matched" ? 3 : candidate.geography === "mismatched" ? -6 : 0;
  const freshnessScore = candidate.freshness === "dated" ? 2 : candidate.freshness === "current-year" ? 1 : candidate.freshness === "stale" ? -4 : 0;
  const articleBonus = /\/20\d{2}\/|\/news\/|\/article\/|\/press-releases?\//.test(url) ? 0.5 : 0;
  const genericPenalty = genericTitles.test(candidate.title.trim()) ? 4 : 0;
  return signalScore + authorityBonus + geographyScore + freshnessScore + articleBonus - genericPenalty;
}

/** Review Agent: chooses whether a discovered event merits one bounded follow-up. */
export const ReviewAgent = {
  decide(target: CountryTarget, candidates: ReviewedCandidate[]): ReviewDecision {
    const ranked = [...candidates].sort((left, right) => candidateScore(right) - candidateScore(left));
    const candidate = ranked[0];
    if (!candidate) return { action: "monitor", reason: "No distinct candidate remained after duplicate filtering." };
    if (candidate.geography !== "matched") {
      return {
        action: "monitor",
        candidate,
        reason: candidate.geography === "mismatched"
          ? "The strongest candidate points to another country, so no follow-up was authorized."
          : "The strongest candidate does not contain enough country-specific evidence for a follow-up.",
      };
    }
    if (!candidate.materialSignals.length || genericTitles.test(candidate.title.trim())) {
      return {
        action: "monitor",
        candidate,
        reason: "The strongest country-aligned result is not a concrete business or policy event.",
      };
    }
    if (candidate.freshness === "stale") {
      return { action: "monitor", candidate, reason: "The strongest material result is stale." };
    }
    const score = candidateScore(candidate);
    const threshold = target.config.mode === "full" ? 5.5 : target.config.mode === "standard" ? 6.5 : 7.5;
    if (score < threshold) {
      return {
        action: "monitor",
        candidate,
        reason: "The best country-aligned event did not meet this profile's evidence threshold.",
      };
    }
    return {
      action: "deepen",
      candidate,
      reason: `Country match and material signal confirmed (${candidate.materialSignals.slice(0, 3).join(", ")}); a focused follow-up is justified.`,
      followUpQuery: `${candidate.title} ${target.countryName} business impact latest official update publication date`,
    };
  },
};

/** Deep-dive Agent: creates a separate follow-up strategy without changing the baseline. */
export const DeepDiveAgent = {
  async run(target: CountryTarget, decision: ReviewDecision, provider: string) {
    if (decision.action !== "deepen" || !decision.followUpQuery) return undefined;
    const strategies = await generateSearchStrategies({
      topic: decision.followUpQuery.slice(0, 280),
      geographies: [target.countryName],
      frequency: target.config.frequency,
      maxQueries: 1,
    });
    if (!strategies.length) return undefined;
    const strategy = strategies[0];
    const continent = geometryCountryById.get(target.countryId)?.continent;
    return {
      query: strategy.query,
      response: await runSearchStrategy(strategy.id, provider, {
        country: target.countryName,
        continent,
      }),
    };
  },
};

/** Queue Agent: owns concurrency and progress only; functional agents stay isolated. */
export const QueueAgent = {
  async run(input: CountryWaveInput): Promise<CountryWaveSummary> {
    const provider = input.runtime.providers[0];
    if (input.runtime.state !== "ready" || !provider) {
      throw new Error(input.runtime.message || "Search API is not ready.");
    }
    const targets = MappingAgent.resolve(input);
    if (!targets.length) {
      throw new Error(
        "No countries are in the default mapping. Open a country search profile and enable ‘Default search mapping’ first.",
      );
    }
    const progress: CountrySearchProgress[] = targets.map((target) => ({
      countryId: target.countryId,
      countryName: target.countryName,
      phase: "queued",
      baseQuery: `${target.countryName} business news${input.configuration.searchBrief ? ` · ${input.configuration.searchBrief}` : ""}`,
      results: 0,
      newSources: 0,
      duplicatesSkipped: 0,
      candidates: [],
      followUpCandidates: [],
      runIds: [],
      attempts: [{
        agent: "Mapping Agent",
        action: "Queued from the saved default mapping",
        timestamp: new Date().toISOString(),
      }],
    }));
    const emit = () => input.onProgress?.(cloned(progress));
    emit();
    await observe({
      agent: "queue_agent",
      status: "active",
      currentTask: `Dispatching ${targets.length} country searches`,
      payload: { countries: targets.map((target) => target.countryName) },
    });
    let cursor = 0;
    const seenCandidateKeys = new Set<string>();
    const worker = async () => {
      while (cursor < targets.length) {
        const index = cursor++;
        const target = targets[index];
        const current = progress[index];
        try {
          current.phase = "searching";
          attempt(current, "Discovery Agent", "Generating a country business-news query", current.baseQuery);
          emit();
          await observe({
            agent: "discovery_agent",
            status: "active",
            currentTask: `Searching ${target.countryName}: ${current.baseQuery}`,
            payload: { country: target.countryName, phase: current.phase, query: current.baseQuery },
          });
          const discovery = await DiscoveryAgent.run(target, provider, input.configuration.searchBrief);
          current.baseQuery = discovery.query;
          current.results += discovery.response.run.resultsCount;
          current.newSources += discovery.response.run.newSources;
          current.candidates = SourceQualityAgent.assess(target.countryName, discovery.response.documents, seenCandidateKeys);
          current.duplicatesSkipped += Math.max(0, discovery.response.documents.length - current.candidates.length);
          current.runIds.push(discovery.response.run.id);
          attempt(current, "Discovery Agent", `Provider returned ${discovery.response.run.resultsCount} results`, discovery.query);
          const qualityCounts = current.candidates.reduce<Record<string, number>>((counts, candidate) => {
            counts[candidate.quality] = (counts[candidate.quality] || 0) + 1;
            return counts;
          }, {});
          const geographyCounts = current.candidates.reduce<Record<string, number>>((counts, candidate) => {
            counts[candidate.geography] = (counts[candidate.geography] || 0) + 1;
            return counts;
          }, {});
          attempt(current, "Source Quality Agent", `Classified ${current.candidates.length} candidates by provenance`);
          if (current.duplicatesSkipped) {
            attempt(current, "Source Quality Agent", `Suppressed ${current.duplicatesSkipped} duplicate result${current.duplicatesSkipped === 1 ? "" : "s"}`);
          }
          await observe({
            agent: "source_quality_agent",
            status: "active",
            currentTask: `Classified ${current.candidates.length} ${target.countryName} candidates`,
            outcome: JSON.stringify(qualityCounts),
            payload: {
              country: target.countryName,
              runId: discovery.response.run.id,
              qualityCounts,
              geographyCounts,
            },
          });

          current.phase = "reviewing";
          emit();
          current.decision = ReviewAgent.decide(target, current.candidates);
          attempt(
            current,
            "Review Agent",
            `${current.decision.action === "deepen" ? "Authorized a focused follow-up" : "Retained baseline monitoring"}: ${current.decision.reason}`,
            current.decision.followUpQuery,
          );
          await observe({
            agent: "review_agent",
            status: "review",
            currentTask: `${current.decision.action === "deepen" ? "Deepen" : "Monitor"} ${target.countryName}`,
            outcome: current.decision.reason,
            payload: {
              country: target.countryName,
              action: current.decision.action,
              query: current.decision.followUpQuery,
              runIds: current.runIds,
            },
            decision: `${current.decision.action === "deepen" ? "Deepen" : "Monitor"} ${target.countryName} business-news search`,
            reason: current.decision.reason,
            expectedImpact: current.decision.action === "deepen"
              ? "Add one bounded follow-up query for a material signal"
              : "Avoid unnecessary search cost while retaining baseline results",
            decisionApprovalStatus: "auto-approved",
            actions: [{
              type: current.decision.action === "deepen" ? "deep_search" : "monitor",
              country: target.countryName,
              query: current.decision.followUpQuery,
            }],
          });
          if (current.decision.action === "deepen") {
            current.phase = "deepening";
            emit();
            attempt(current, "Deep-dive Agent", "Running the focused follow-up", current.decision.followUpQuery);
            await observe({
              agent: "deep_dive_agent",
              status: "active",
              currentTask: `Deep search for ${target.countryName}: ${current.decision.followUpQuery}`,
              payload: { country: target.countryName, query: current.decision.followUpQuery },
            });
            const followUp = await DeepDiveAgent.run(target, current.decision, provider);
            if (followUp) {
              current.results += followUp.response.run.resultsCount;
              current.newSources += followUp.response.run.newSources;
              current.followUpCandidates = SourceQualityAgent.assess(target.countryName, followUp.response.documents, seenCandidateKeys);
              current.duplicatesSkipped += Math.max(0, followUp.response.documents.length - current.followUpCandidates.length);
              current.runIds.push(followUp.response.run.id);
              attempt(current, "Deep-dive Agent", `Follow-up returned ${followUp.response.run.resultsCount} results`, followUp.query);
            }
          }
          current.phase = "completed";
          attempt(current, "Queue Agent", "Country pipeline completed");
          await observe({
            agent: "queue_agent",
            status: "active",
            currentTask: `Completed ${target.countryName}: ${current.results} results, ${current.newSources} new sources`,
            outcome: "completed",
            payload: { country: target.countryName, results: current.results, newSources: current.newSources, runIds: current.runIds },
          });
        } catch (error) {
          current.phase = "failed";
          current.error = error instanceof Error ? error.message : "Country search failed.";
          attempt(current, "Queue Agent", `Country pipeline failed: ${current.error}`);
          await observe({
            agent: "queue_agent",
            status: "review",
            currentTask: `${target.countryName} search failed`,
            outcome: current.error,
            payload: { country: target.countryName, phase: current.phase },
          });
        }
        emit();
      }
    };
    const concurrency = Math.max(1, Math.min(5, input.concurrency ?? 3, targets.length));
    await Promise.all(Array.from({ length: concurrency }, () => worker()));
    const completedCount = progress.filter((item) => item.phase === "completed").length;
    const workerSummary = `Wave complete: ${completedCount}/${progress.length} countries completed · waiting for the next assignment`;
    await Promise.all([
      observe({ agent: "discovery_agent", status: "ready", currentTask: workerSummary, outcome: "wave_complete" }),
      observe({ agent: "source_quality_agent", status: "ready", currentTask: workerSummary, outcome: "wave_complete" }),
      observe({ agent: "review_agent", status: "ready", currentTask: workerSummary, outcome: "wave_complete" }),
      observe({ agent: "deep_dive_agent", status: "ready", currentTask: workerSummary, outcome: "wave_complete" }),
    ]);
    await observe({
      agent: "queue_agent",
      status: "ready",
      currentTask: `Country wave finished: ${completedCount}/${progress.length} completed`,
      outcome: "wave_complete",
      payload: { countries: progress.map((item) => ({ country: item.countryName, phase: item.phase })) },
    });
    const runIds = progress.flatMap((item) => item.runIds);
    return {
      provider,
      countries: cloned(progress),
      strategiesRun: runIds.length,
      results: progress.reduce((total, item) => total + item.results, 0),
      newSources: progress.reduce((total, item) => total + item.newSources, 0),
      documents: progress.reduce(
        (total, item) => total + item.candidates.length + item.followUpCandidates.length,
        0,
      ),
      runIds,
    };
  },
};

export function countriesForContinent(continentId: string) {
  const continent = continents.find((item) => item.id === continentId);
  return continent
    ? geometryCountries.filter((country) => country.continent === continent.name).map((country) => country.id)
    : [];
}
