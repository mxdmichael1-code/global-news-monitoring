"use client";

/**
 * Main dashboard orchestrator backed exclusively by persisted API search data.
 */
import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from "react";
import Link from "next/link";
import { ArrowLeft, Bot, ChevronRight, Globe2, Maximize2, Minimize2, Radio, Search, Settings2, SlidersHorizontal, X } from "lucide-react";
import { WorldMap } from "@/components/Map/WorldMap";
import { GeographyTree } from "@/components/Navigation/GeographyTree";
import { IntelligencePanel } from "@/components/Dashboard/IntelligencePanel";
import { LiveSourceFeed } from "@/components/Sources/LiveSourceFeed";
import { FilterPanel, GlobalSearchResults, SearchConfigPanel } from "@/components/Search/ControlPanels";
import { continents } from "@/lib/mockData";
import { geometryCountries, geometryCountryById } from "@/lib/geography";
import {
  dashboardReducer,
  DASHBOARD_PREFERENCES_KEY,
  initialDashboardState,
  type CountrySearchConfiguration,
  type DashboardState,
} from "@/lib/dashboardState";
import {
  getDashboardRuntime,
  getLiveDashboardSnapshot,
  type DashboardRuntime,
  type LiveDashboardSnapshot,
} from "@/lib/dashboardApi";
import {
  QueueAgent,
  countriesForContinent,
  type CountrySearchProgress,
} from "@/lib/countrySearchAgents";

const checkingRuntime: DashboardRuntime = {
  state: "checking",
  retrievalMode: "unknown",
  providers: [],
  message: "Checking backend and search-provider readiness…",
};

export default function Home() {
  const [state, dispatch] = useReducer(dashboardReducer, initialDashboardState);
  const [searchFocus, setSearchFocus] = useState(false);
  const [runtime, setRuntime] = useState<DashboardRuntime>(checkingRuntime);
  const [searchNotice, setSearchNotice] = useState<string>();
  const [countryProgress, setCountryProgress] = useState<CountrySearchProgress[]>([]);
  const [snapshot, setSnapshot] = useState<LiveDashboardSnapshot>();
  const [snapshotLoading, setSnapshotLoading] = useState(false);
  const [searchPanelMinimized, setSearchPanelMinimized] = useState(false);
  const [preferencesReady, setPreferencesReady] = useState(false);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const completedRefreshRef = useRef(0);
  const debouncedQuery = useDebounced(state.query, 220);

  const refreshSnapshot = useCallback(async () => {
    setSnapshotLoading(true);
    try {
      setSnapshot(await getLiveDashboardSnapshot());
    } catch {
      // Runtime banner communicates backend state; stale live data remains visible.
    } finally {
      setSnapshotLoading(false);
    }
  }, []);

  // Readiness and persisted dashboard data are probed independently.
  useEffect(() => {
    let active = true;
    getDashboardRuntime().then((result) => {
      if (active) {
        setRuntime(result);
        if (result.state === "ready") void refreshSnapshot();
      }
    });
    return () => { active = false; };
  }, [refreshSnapshot]);

  useEffect(() => {
    // Hydrate once before enabling writes; otherwise defaults could overwrite saved preferences.
    try {
      const stored = window.localStorage.getItem(DASHBOARD_PREFERENCES_KEY);
      if (stored) {
        const preferences = parseDashboardPreferences(stored);
        dispatch({ type: "HYDRATE_PREFERENCES", preferences });
      }
    } catch {
      window.localStorage.removeItem(DASHBOARD_PREFERENCES_KEY);
    } finally {
      setPreferencesReady(true);
    }
  }, []);

  useEffect(() => {
    if (!preferencesReady) return;
    // Only operator preferences are device-local; source records and search results are not cached here.
    window.localStorage.setItem(DASHBOARD_PREFERENCES_KEY, JSON.stringify({
      filters: state.filters,
      searchConfiguration: state.searchConfiguration,
      timeRange: state.timeRange,
      frequency: state.frequency,
    }));
  }, [preferencesReady, state.filters, state.frequency, state.searchConfiguration, state.timeRange]);

  useEffect(() => {
    // Global shortcuts coordinate overlays that live in separate child components.
    function onKeyDown(event: KeyboardEvent) {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        searchInputRef.current?.focus();
        setSearchFocus(true);
      }
      if (event.key === "Escape") {
        setSearchFocus(false);
        dispatch({ type: "TOGGLE_FILTER", open: false });
        dispatch({ type: "TOGGLE_CONFIG", open: false });
        dispatch({ type: "SELECT_SOURCE", sourceId: null });
      }
    }
    function onPointerDown(event: PointerEvent) {
      const target = event.target;
      if (target instanceof Element && !target.closest(".search-box,.global-search-results")) {
        setSearchFocus(false);
      }
    }
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("pointerdown", onPointerDown);
    };
  }, []);

  // Search never substitutes demo output: every visible result must come from the live API pipeline.
  const startSearch = useCallback(async (
    countryOverride?: { countryId: string; config: CountrySearchConfiguration },
  ) => {
    if (state.isSearchRunning) return;
    dispatch({ type: "START_SEARCH" });
    setSearchNotice(undefined);
    setCountryProgress([]);
    setSearchPanelMinimized(false);
    completedRefreshRef.current = 0;
    let activeRuntime = runtime;
    if (activeRuntime.state !== "ready") {
      activeRuntime = await getDashboardRuntime();
      setRuntime(activeRuntime);
    }
    try {
      if (activeRuntime.state !== "ready") {
        throw new Error(activeRuntime.message || "The live search API is not ready.");
      }
      const scopeCountryIds = countryOverride
        ? undefined
        : state.selectedCountryId
          ? [state.selectedCountryId]
          : state.selectedContinentId
            ? countriesForContinent(state.selectedContinentId)
            : undefined;
      const summary = await QueueAgent.run({
        configuration: state.searchConfiguration,
        frequency: state.frequency,
        runtime: activeRuntime,
        countryOverride: countryOverride
          ? { countryId: countryOverride.countryId, config: countryOverride.config }
          : undefined,
        scopeCountryIds,
        concurrency: 3,
        onProgress: (items) => {
          setCountryProgress(items);
          const terminal = items.filter((item) => ["completed", "failed"].includes(item.phase)).length;
          if (terminal > completedRefreshRef.current) {
            completedRefreshRef.current = terminal;
            void refreshSnapshot();
          }
        },
      });
      const failures = summary.countries.filter((country) => country.phase === "failed").length;
      if (failures === summary.countries.length) {
        throw new Error("Every country search failed. Review the country status panel for details.");
      }
      await refreshSnapshot();
      dispatch({ type: "FINISH_SEARCH", completedAt: formatUtcTimestamp(new Date()), countryId: countryOverride?.countryId });
      setSearchNotice(
        `LIVE API COUNTRY WAVE ${failures ? "PARTIAL" : "COMPLETE"} · ${summary.countries.length - failures}/${summary.countries.length} countries · ${summary.strategiesRun} strategies · ${summary.results} results · ${summary.newSources} new sources.`,
      );
    } catch (error) {
      dispatch({ type: "FAIL_SEARCH" });
      setSearchNotice(
        `LIVE SEARCH FAILED · ${error instanceof Error ? error.message : "The backend did not complete the request."} No demo result was substituted.`,
      );
    }
  }, [refreshSnapshot, runtime, state.frequency, state.isSearchRunning, state.searchConfiguration, state.selectedContinentId, state.selectedCountryId]);

  const navigateContinent = useCallback((id: string) => dispatch({ type: "NAVIGATE_CONTINENT", continentId: id }), []);
  const navigateCountry = useCallback((id: string) => dispatch({ type: "NAVIGATE_COUNTRY", countryId: id }), []);
  const navigateBack = useCallback(() => dispatch({ type: "BACK" }), []);
  const navigateWorld = useCallback(() => dispatch({ type: "NAVIGATE_WORLD" }), []);
  const selectedContinent = continents.find((continent) => continent.id === state.selectedContinentId);
  const selectedCountry = geometryCountryById.get(state.selectedCountryId || "");
  const sourceCounts = useMemo(() => (snapshot?.sources || []).reduce<Record<string, number>>((counts, source) => {
    const countryName = source.country || (geometryCountries.some((country) => country.name === source.continent) ? source.continent : undefined);
    if (countryName) counts[countryName] = (counts[countryName] || 0) + 1;
    return counts;
  }, {}), [snapshot]);
  const scopedProgress = countryProgress.filter((item) => {
    if (selectedCountry) return item.countryId === selectedCountry.id;
    if (selectedContinent) return geometryCountryById.get(item.countryId)?.continent === selectedContinent.name;
    return true;
  });
  const scopedSources = (snapshot?.sources || []).filter((source) => {
    const countryName = source.country || (geometryCountries.some((country) => country.name === source.continent) ? source.continent : undefined);
    if (selectedCountry) return countryName === selectedCountry.name;
    if (selectedContinent) return source.continent === selectedContinent.name || geometryCountries.some((country) => country.name === countryName && country.continent === selectedContinent.name);
    return true;
  });
  const progressPercent = searchProgressPercent(countryProgress);
  const headlineMetrics = {
    sources: scopedSources.length,
    results: scopedProgress.reduce((sum, item) => sum + item.results, 0),
    completion: scopedProgress.length ? Math.round(scopedProgress.reduce((sum, item) => sum + countryProgressPercent(item.phase), 0) / scopedProgress.length) : 0,
  };
  const searchableSources = (snapshot?.sources || []).map((source) => ({
    id: source.id,
    title: source.name,
    source: source.domain,
    industry: source.industryFocus.join(" "),
    country: source.country || source.continent,
  }));
  const routineCountryCount = Object.values(state.searchConfiguration.countries)
    .filter((config) => config.enabled && config.inDefaultMapping).length;

  return (
    <main className="command-center">
      <TopBar
        state={state}
        dispatch={dispatch}
        onSearchFocus={setSearchFocus}
        onRunSearch={() => void startSearch()}
        routineCountryCount={routineCountryCount}
        searchInputRef={searchInputRef}
      />
      <DashboardDataBanner runtime={runtime} />
      {searchFocus && (
        <GlobalSearchResults
          query={debouncedQuery}
          items={searchableSources}
          onCountry={(id) => {
            dispatch({ type: "NAVIGATE_COUNTRY", countryId: id });
            dispatch({ type: "SET_QUERY", query: "" });
            setSearchFocus(false);
          }}
          onSource={(id) => {
            dispatch({ type: "SELECT_SOURCE", sourceId: id });
            setSearchFocus(false);
          }}
        />
      )}
      {state.filterOpen && <FilterPanel state={state} dispatch={dispatch} />}
      {state.configOpen && (
        <SearchConfigPanel
          state={state}
          dispatch={dispatch}
          onRunSearch={() => void startSearch()}
        />
      )}
      {searchNotice && (
        <div className={`dashboard-search-notice ${searchNotice.startsWith("LIVE API") ? "live" : searchNotice.startsWith("LOCAL") ? "demo" : "error"}`} role="status">
          <span>{searchNotice}</span>
          <button aria-label="Dismiss search status" onClick={() => setSearchNotice(undefined)}><X /></button>
        </div>
      )}
      {countryProgress.length > 0 && (
        <CountrySearchStatusPanel
          items={countryProgress}
          running={state.isSearchRunning}
          minimized={searchPanelMinimized}
          progressPercent={progressPercent}
          onToggleMinimized={() => setSearchPanelMinimized((value) => !value)}
          onClose={() => setCountryProgress([])}
        />
      )}

      <section className="workspace">
        <div className="left-stack">
          <GeographyTree
            state={state}
            dispatch={dispatch}
            sourceCounts={sourceCounts}
            progress={countryProgress}
            onRunSearch={(countryId, config) => void startSearch({ countryId, config })}
          />
        </div>
        <section className="map-stage panel">
          <div className="context-strip">
            <button className="back-control" disabled={state.mapLevel === "world"} onClick={() => dispatch({ type: "BACK" })}><ArrowLeft /> BACK</button>
            <nav className="breadcrumb" aria-label="Map breadcrumb">
              <button onClick={() => dispatch({ type: "NAVIGATE_WORLD" })}>GLOBAL</button>
              {selectedContinent && <><ChevronRight /><button onClick={() => dispatch({ type: "NAVIGATE_CONTINENT", continentId: selectedContinent.id })}>{selectedContinent.name.toUpperCase()}</button></>}
              {selectedCountry && <><ChevronRight /><span className="current" aria-current="page">{selectedCountry.name.toUpperCase()}</span></>}
            </nav>
            <div className="live-pill"><i /> LIVE API DATA</div>
          </div>
          <WorldMap
            key={`${state.mapLevel}:${state.selectedContinentId || "world"}:${state.selectedCountryId || "all"}`}
            level={state.mapLevel}
            selectedContinentId={state.selectedContinentId}
            selectedCountryId={state.selectedCountryId}
            selectedWaveId={state.selectedWaveId}
            searchConfiguration={state.searchConfiguration}
            simulationStage={state.searchStage}
            isSearchRunning={state.isSearchRunning}
            sourceCounts={sourceCounts}
            countryProgress={countryProgress}
            onNavigateContinent={navigateContinent}
            onNavigateCountry={navigateCountry}
            onBack={navigateBack}
            onGlobal={navigateWorld}
          />
          <div className="map-selection-card">
            <div><span className="eyebrow">{state.mapLevel === "world" ? "LIVE GLOBAL SOURCE MAP" : state.mapLevel === "continent" ? "LIVE CONTINENT INTELLIGENCE" : "LIVE COUNTRY INTELLIGENCE"}</span><h2>{selectedCountry?.name || selectedContinent?.name || "Worldwide activity"}</h2></div>
            <Mini value={headlineMetrics.sources} label="source records" />
            <Mini value={headlineMetrics.results} label="API results this wave" />
            <Mini value={`${headlineMetrics.completion}%`} label="completion" />
            <div className="selection-note">{state.mapLevel === "world" ? "Select any country shape to open its continent" : state.mapLevel === "continent" ? "Select a country to inspect its intelligence" : "Country view · use Back to return one level"}</div>
          </div>
        </section>
        <IntelligencePanel state={state} snapshot={snapshot} progress={countryProgress} />
      </section>
      <LiveSourceFeed
        state={state}
        sources={snapshot?.sources || []}
        runs={snapshot?.runs || []}
        loading={snapshotLoading}
        onRefresh={() => void refreshSnapshot()}
      />
    </main>
  );
}

function TopBar({
  state,
  dispatch,
  onSearchFocus,
  onRunSearch,
  searchInputRef,
  routineCountryCount,
}: {
  state: typeof initialDashboardState;
  dispatch: React.Dispatch<Parameters<typeof dashboardReducer>[1]>;
  onSearchFocus: (value: boolean) => void;
  onRunSearch: () => void;
  searchInputRef: React.RefObject<HTMLInputElement | null>;
  routineCountryCount: number;
}) {
  return (
    <header className="topbar">
      <div className="brand"><div className="brand-mark"><Globe2 /></div><div><h1>GLOBAL INTELLIGENCE <span>NETWORK</span></h1><p>GLOBAL INFORMATION MONITORING CONTROL PLANE</p></div></div>
      <div className="wave-status"><span>LAST SEARCH ACTIVITY</span><b>{state.lastSearchCompletedAt}</b><small><i /> {state.isSearchRunning ? "SEARCHING" : "CONTROL PLANE READY"}</small></div>
      <div className="command-controls">
        <label className="search-box"><Search /><input ref={searchInputRef} aria-label="Search live intelligence records" value={state.query} onFocus={() => onSearchFocus(true)} onChange={(event) => dispatch({ type: "SET_QUERY", query: event.target.value })} placeholder="Country or live source…" /><kbd>⌘K</kbd></label>
        <label><span>TIME RANGE</span><select aria-label="Dashboard time range" value={state.timeRange} onChange={(event) => dispatch({ type: "SET_TIME_RANGE", value: event.target.value })}>{["Current wave", "Last 12 hours", "Last 24 hours", "Last 7 days"].map((value) => <option key={value}>{value}</option>)}</select></label>
        <label><span>STRATEGY CADENCE</span><select aria-label="Desired search strategy cadence" title="Stored as strategy metadata; this control does not start an automatic scheduler." value={state.frequency} onChange={(event) => dispatch({ type: "SET_FREQUENCY", value: event.target.value })}>{["Manual", "Every 6 hours", "Every 12 hours", "Every 24 hours", "Weekly"].map((value) => <option key={value}>{value}</option>)}</select></label>
        <button className={`icon-btn ${state.filterOpen ? "active" : ""}`} aria-label="Open filters" aria-pressed={state.filterOpen} onClick={() => dispatch({ type: "TOGGLE_FILTER" })}><SlidersHorizontal /></button>
        <button className={`icon-btn ${state.configOpen ? "active" : ""}`} aria-label="Open search configuration" aria-pressed={state.configOpen} onClick={() => dispatch({ type: "TOGGLE_CONFIG", open: true })}><Settings2 /></button>
        <Link className="icon-btn governance-link" href="/settings" aria-label="Open Intelligence Control Center" title="Intelligence Control Center"><Bot /></Link>
        <button className="run-btn" onClick={onRunSearch} disabled={state.isSearchRunning} title={routineCountryCount ? `${routineCountryCount} countries in the saved routine mapping` : "Select countries in the geographic index before running a global search"}><Radio />{state.isSearchRunning ? "SEARCHING" : `RUN SEARCH · ${routineCountryCount}`}</button>
      </div>
    </header>
  );
}

function DashboardDataBanner({ runtime }: { runtime: DashboardRuntime }) {
  const status = runtime.state === "ready"
    ? `API SEARCH READY · ${runtime.providers.join(", ")} · ${runtime.retrievalMode}`
    : runtime.state === "checking"
      ? "CHECKING API SEARCH READINESS"
      : runtime.state === "unconfigured"
        ? "API SEARCH NOT CONFIGURED"
        : "API SEARCH OFFLINE";
  return (
    <div className={`dashboard-data-banner ${runtime.state}`} role="status">
      <strong>LIVE API DATA ONLY</strong>
      <span>Map, metrics, source registry, runs, agents, and decisions contain no seeded dashboard rows.</span>
      <em>{status}</em>
    </div>
  );
}

function CountrySearchStatusPanel({ items, running, minimized, progressPercent, onToggleMinimized, onClose }: { items: CountrySearchProgress[]; running: boolean; minimized: boolean; progressPercent: number; onToggleMinimized: () => void; onClose: () => void }) {
  const active = items.filter((item) => ["searching", "reviewing", "deepening"].includes(item.phase)).length;
  const queued = items.filter((item) => item.phase === "queued").length;
  const finished = items.filter((item) => item.phase === "completed").length;
  return (
    <section className={`country-search-status-panel ${minimized ? "minimized" : ""}`} aria-live="polite">
      <header>
        <div>
          <span className="eyebrow">COUNTRY SEARCH AGENT QUEUE</span>
          <h2>{running ? `${active} searching · ${queued} waiting` : `${finished}/${items.length} countries completed`}</h2>
        </div>
        <div className="country-agent-panel-actions">
          <small>{progressPercent}% · 3-country parallel limit · each country runs independently</small>
          <button aria-label={minimized ? "Expand country search status" : "Minimize country search status"} onClick={onToggleMinimized}>{minimized ? <Maximize2 /> : <Minimize2 />}</button>
          <button aria-label="Close country search status" onClick={onClose}><X /></button>
        </div>
      </header>
      <div className="country-agent-progress"><i style={{ width: `${progressPercent}%` }} /></div>
      {!minimized && <div className="country-agent-grid">
        {items.map((item) => (
          <article className={`country-agent-card ${item.phase}`} key={item.countryId}>
            <div className="country-agent-head">
              <span><i /> <b>{item.countryName}</b></span>
              <strong>{countryPhaseLabel(item.phase)}</strong>
            </div>
            <p>{item.baseQuery}</p>
            {item.error ? (
              <div className="country-agent-error">{item.error}</div>
            ) : (
              <>
                <div className="country-agent-metrics">
                  <span><b>{item.results}</b> results</span>
                  <span><b>{item.newSources}</b> new sources</span>
                  <span><b>{item.runIds.length}</b> strategies</span>
                  <span><b>{item.duplicatesSkipped}</b> duplicates hidden</span>
                </div>
                {item.decision && (
                  <div className={`agent-decision ${item.decision.action}`}>
                    <b>REVIEW AGENT · {item.decision.action === "deepen" ? "DEEPENED" : "MONITOR"}</b>
                    <small>{item.decision.reason}</small>
                  </div>
                )}
                {item.attempts.length > 0 && (
                  <div className="agent-attempts">
                    <span>AGENT ACTIVITY & QUERY REFINEMENT</span>
                    {item.attempts.slice(-6).map((entry, index) => (
                      <div key={`${entry.timestamp}-${index}`}><b>{entry.agent}</b><small>{entry.action}</small>{entry.query && <code>{entry.query}</code>}</div>
                    ))}
                  </div>
                )}
                {item.candidates.length > 0 && (
                  <div className="country-candidates">
                    <span>DISCOVERY CANDIDATES</span>
                    {item.candidates.slice(0, 4).map((candidate) => (
                      <a href={candidate.url} target="_blank" rel="noreferrer" key={candidate.id}>
                        <b>{candidate.title}</b>
                        <small>{new URL(candidate.url).hostname}<em>{candidate.quality}</em></small>
                      </a>
                    ))}
                  </div>
                )}
                {item.followUpCandidates.length > 0 && (
                  <div className="country-candidates follow-up">
                    <span>DEEP-DIVE RESULTS</span>
                    {item.followUpCandidates.slice(0, 3).map((candidate) => (
                      <a href={candidate.url} target="_blank" rel="noreferrer" key={candidate.id}>
                        <b>{candidate.title}</b>
                        <small>{new URL(candidate.url).hostname}<em>{candidate.quality}</em></small>
                      </a>
                    ))}
                  </div>
                )}
              </>
            )}
          </article>
        ))}
      </div>}
    </section>
  );
}

function countryPhaseLabel(phase: CountrySearchProgress["phase"]) {
  return {
    queued: "WAITING",
    searching: "DISCOVERY",
    reviewing: "AGENT REVIEW",
    deepening: "DEEP SEARCH",
    completed: "COMPLETE",
    failed: "FAILED",
  }[phase];
}

function Mini({ value, label }: { value: string | number; label: string }) {
  return <div className="metric-mini"><b>{typeof value === "number" ? value.toLocaleString() : value}</b><span>{label}</span></div>;
}

function useDebounced<T>(value: T, delayMs: number) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const id = window.setTimeout(() => setDebounced(value), delayMs);
    return () => window.clearTimeout(id);
  }, [value, delayMs]);
  return debounced;
}

function formatUtcTimestamp(date: Date) {
  const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  const two = (value: number) => String(value).padStart(2, "0");
  return `${two(date.getUTCDate())} ${months[date.getUTCMonth()]} ${date.getUTCFullYear()} · ${two(date.getUTCHours())}:${two(date.getUTCMinutes())} UTC`;
}

function countryProgressPercent(phase: CountrySearchProgress["phase"]) {
  return { queued: 0, searching: 30, reviewing: 60, deepening: 80, completed: 100, failed: 100 }[phase];
}

function searchProgressPercent(items: CountrySearchProgress[]) {
  if (!items.length) return 0;
  return Math.round(items.reduce((sum, item) => sum + countryProgressPercent(item.phase), 0) / items.length);
}

function parseDashboardPreferences(stored: string): Partial<Pick<DashboardState, "filters" | "searchConfiguration" | "timeRange" | "frequency">> {
  const parsed = JSON.parse(stored) as Partial<DashboardState>;
  // Merge stored fragments onto current defaults so older browser data can omit newly added fields.
  const searchConfiguration = parsed.searchConfiguration && typeof parsed.searchConfiguration === "object"
    ? {
        ...initialDashboardState.searchConfiguration,
        ...parsed.searchConfiguration,
        regions: {
          ...initialDashboardState.searchConfiguration.regions,
          ...(parsed.searchConfiguration.regions || {}),
        },
        countries: Object.fromEntries(
          Object.entries(parsed.searchConfiguration.countries || {}).map(([countryId, config]) => [
            countryId,
            {
              ...config,
              // Existing explicit country profiles become saved mappings on upgrade.
              inDefaultMapping: config.inDefaultMapping ?? true,
            },
          ]),
        ),
        topicPriorities: Array.isArray(parsed.searchConfiguration.topicPriorities)
          ? parsed.searchConfiguration.topicPriorities.filter((topic): topic is string => typeof topic === "string")
          : initialDashboardState.searchConfiguration.topicPriorities,
        searchBrief: typeof parsed.searchConfiguration.searchBrief === "string"
          ? parsed.searchConfiguration.searchBrief.trim().slice(0, 600)
          : "",
      }
    : undefined;
  return {
    filters: parsed.filters && typeof parsed.filters === "object"
      ? { ...initialDashboardState.filters, ...parsed.filters }
      : undefined,
    searchConfiguration,
    timeRange: typeof parsed.timeRange === "string" ? parsed.timeRange : undefined,
    frequency: typeof parsed.frequency === "string" ? parsed.frequency : undefined,
  };
}
