"use client";

/**
 * Dashboard overlays for result filters, regional search policy, and global seeded-data search.
 * Draft filters remain local until Apply; configuration changes dispatch to shared dashboard state.
 */
import { useMemo, useState } from "react";
import { Check, Filter, Languages, Radio, Search, ShieldCheck, X } from "lucide-react";
import { continents, industries, type SearchMode } from "@/lib/mockData";
import { countryMatchesQuery, geometryCountries } from "@/lib/geography";
import { getContinentConfigurationSummary, type DashboardAction, type DashboardFilters, type DashboardState } from "@/lib/dashboardState";

const emptyFilters: DashboardFilters = {
  continentId: "all",
  countryId: "all",
  industry: "all",
  updateType: "all",
  sourceType: "all",
  language: "all",
  recordState: "all",
  publicationRange: "all",
  detectionRange: "all",
};

const rangeOptions = [
  { value: "all", label: "All seeded dates" },
  { value: "12h", label: "Latest 12 hours" },
  { value: "24h", label: "Latest 24 hours" },
  { value: "7d", label: "Latest 7 days" },
];

export function FilterPanel({ state, dispatch }: { state: DashboardState; dispatch: React.Dispatch<DashboardAction> }) {
  // The popover edits a draft so closing it cannot partially apply a multi-field filter change.
  const [draft, setDraft] = useState(state.filters);
  const countries = useMemo(() => draft.continentId === "all"
    ? geometryCountries
    : geometryCountries.filter((country) => country.continent === continents.find((continent) => continent.id === draft.continentId)?.name), [draft.continentId]);

  function field(key: keyof DashboardFilters, label: string, values: { value: string; label: string }[]) {
    return (
      <label>
        <span>{label}</span>
        <select
          aria-label={label}
          value={draft[key]}
          onChange={(event) => setDraft((current) => ({
            ...current,
            [key]: event.target.value,
            ...(key === "continentId" ? { countryId: "all" } : {}),
          }))}
        >
          {values.map((value) => <option key={value.value} value={value.value}>{value.label}</option>)}
        </select>
      </label>
    );
  }

  return (
    <div className="popover filter-popover" role="dialog" aria-label="Result filters">
      <header><span><Filter /> RESULT FILTERS</span><button aria-label="Close filters" onClick={() => dispatch({ type: "TOGGLE_FILTER", open: false })}><X /></button></header>
      <div className="filter-grid">
        {field("continentId", "Geographic level / continent", [{ value: "all", label: "All continents" }, ...continents.map((continent) => ({ value: continent.id, label: continent.name }))])}
        {field("countryId", "Country", [{ value: "all", label: "All countries" }, ...countries.map((country) => ({ value: country.id, label: country.name }))])}
        {field("industry", "Industry", [{ value: "all", label: "All industries" }, ...industries.map((industry) => ({ value: industry.name, label: industry.name }))])}
        {field("updateType", "Event type", ["all", "Policy & Regulation", "Corporate", "Market", "Research", "Coverage"].map((value) => ({ value, label: value === "all" ? "All event types" : value })))}
        {field("sourceType", "Source type", ["all", "government", "company", "media", "industry_association", "research"].map((value) => ({ value, label: value === "all" ? "All source types" : value.replaceAll("_", " ") })))}
        {field("language", "Language", ["all", "English", "Chinese", "Japanese", "German", "French", "Spanish"].map((value) => ({ value, label: value === "all" ? "All languages" : value })))}
        {field("recordState", "New or updated", ["all", "NEW", "UPDATED", "MONITORING", "ALERT"].map((value) => ({ value, label: value === "all" ? "All records" : value })))}
        {field("publicationRange", "Publication-time range", rangeOptions)}
        {field("detectionRange", "Detection-time range", rangeOptions)}
      </div>
      <footer>
        <button onClick={() => setDraft(emptyFilters)}>RESET DRAFT</button>
        <button className="run-btn" onClick={() => dispatch({ type: "SET_FILTERS", filters: draft })}><Check /> APPLY FILTERS</button>
      </footer>
    </div>
  );
}

export function SearchConfigPanel({
  state,
  dispatch,
  onRunSearch,
}: {
  state: DashboardState;
  dispatch: React.Dispatch<DashboardAction>;
  onRunSearch: () => void;
}) {
  function toggleTopic(topic: string) {
    const topics = state.searchConfiguration.topicPriorities.includes(topic)
      ? state.searchConfiguration.topicPriorities.filter((item) => item !== topic)
      : [...state.searchConfiguration.topicPriorities, topic];
    dispatch({ type: "SET_TOPIC_PRIORITIES", topics });
  }

  return (
    <div className="drawer-backdrop" onMouseDown={(event) => event.target === event.currentTarget && dispatch({ type: "TOGGLE_CONFIG", open: false })}>
      <aside className="config-drawer" role="dialog" aria-modal="true" aria-label="Search coverage configuration">
        <header><div><span className="eyebrow">SEARCH SYSTEM</span><h2>Coverage configuration</h2><p>Manage activation, collection depth, language coverage, and regional search behavior.</p></div><button aria-label="Close search configuration" onClick={() => dispatch({ type: "TOGGLE_CONFIG", open: false })}><X /></button></header>
        <div className="config-drawer-body">
          {continents.map((continent) => {
            const config = state.searchConfiguration.regions[continent.id];
            const summary = getContinentConfigurationSummary(state, continent.id);
            return (
              <section className="config-card" key={continent.id}>
                <div className="config-card-head">
                  <span><i className={`status-icon ${summary.enabled ? "complete" : "disabled"}`} /><b>{continent.name}</b><small>{summary.status === "customized" ? `Customized · ${summary.exceptionCount} country exception${summary.exceptionCount === 1 ? "" : "s"}` : summary.enabled ? `${summary.frequency} · standardized` : "Disabled"}</small></span>
                  <button className={`mini-toggle ${summary.enabled ? "on" : ""}`} aria-label={`${summary.enabled ? "Disable" : "Enable"} ${continent.name} search`} aria-pressed={summary.enabled} onClick={() => dispatch({ type: "SET_CONTINENT_MAPPING", continentId: continent.id, enabled: !summary.enabled })}><i /></button>
                </div>
                <div className="config-fields">
                  <label><span>SEARCH MODE</span><select aria-label={`${continent.name} configuration search mode`} value={config.mode} onChange={(event) => {
                    const mode = event.target.value as SearchMode;
                    if (mode === "off") dispatch({ type: "SET_CONTINENT_MAPPING", continentId: continent.id, enabled: false });
                    else {
                      if (!summary.enabled) dispatch({ type: "SET_CONTINENT_MAPPING", continentId: continent.id, enabled: true });
                      dispatch({ type: "SET_REGION_CONFIG", regionId: continent.id, config: { ...config, mode, enabled: true } });
                    }
                  }}><option value="full">Full</option><option value="standard">Standard</option><option value="lightweight">Lightweight</option><option value="off">Off</option></select></label>
                  <label><span>DESIRED CADENCE</span><select aria-label={`${continent.name} desired strategy cadence`} title="Stored locally as strategy metadata; no automatic scheduler is started." value={config.frequency} onChange={(event) => dispatch({ type: "SET_REGION_CONFIG", regionId: continent.id, config: { ...config, frequency: event.target.value } })}>{["Manual", "Every 6 hours", "Every 12 hours", "Every 24 hours", "Weekly"].map((value) => <option key={value}>{value}</option>)}</select></label>
                  <label className="inline-check"><input aria-label={`${continent.name} province/state search`} type="checkbox" checked={config.provinceSearch} onChange={(event) => dispatch({ type: "SET_REGION_CONFIG", regionId: continent.id, config: { ...config, provinceSearch: event.target.checked } })} /><span>Province/state search where configured</span></label>
                </div>
                <div className="language-line"><Languages /><span>LOCAL LANGUAGE + ENGLISH</span><small>{summary.enabled ? "All countries are included; open the map to remove exceptions" : "No countries selected"}</small></div>
              </section>
            );
          })}
          <section className="topic-priorities">
            <h3>TOPIC PRIORITIES</h3>
            {["Semiconductors", "Energy", "Regulation", "Artificial Intelligence", "Trade & Logistics"].map((topic) => (
              <label key={topic}><input type="checkbox" checked={state.searchConfiguration.topicPriorities.includes(topic)} onChange={() => toggleTopic(topic)} /><span>{topic}</span></label>
            ))}
          </section>
        </div>
        <footer>
          <div><ShieldCheck /><span><b>Device-local search configuration</b><small>Saved in this browser. Cadence is metadata only; API execution begins when you choose Run.</small></span></div>
          <button onClick={() => dispatch({ type: "TOGGLE_CONFIG", open: false })}>SAVE & CLOSE</button>
          <button className="run-btn" disabled={state.isSearchRunning} onClick={() => { dispatch({ type: "TOGGLE_CONFIG", open: false }); onRunSearch(); }}><Radio /> SAVE & RUN</button>
        </footer>
      </aside>
    </div>
  );
}

export function GlobalSearchResults({ query, onCountry, onSource, items }: { query: string; onCountry: (id: string) => void; onSource: (id: string) => void; items: { id: string; title: string; source: string; industry?: string; companies?: string[]; country?: string }[] }) {
  // Search the static geography index and the current live API source snapshot.
  const normalizedQuery = query.trim().toLowerCase();
  if (normalizedQuery.length < 2) return null;
  const countryMatches = geometryCountries.filter((country) => countryMatchesQuery(country, normalizedQuery)).slice(0, 6);
  const sourceMatches = items.filter((item) => `${item.title} ${item.source} ${item.industry || ""} ${(item.companies || []).join(" ")} ${item.country || ""}`.toLowerCase().includes(normalizedQuery)).slice(0, 6);
  return (
    <div className="global-search-results" role="dialog" aria-label="Live intelligence search results">
      <header><Search /> LIVE DATA SEARCH RESULTS <small>{countryMatches.length + sourceMatches.length} MATCHES</small></header>
      {countryMatches.map((country) => <button key={country.id} onClick={() => onCountry(country.id)}><span className="result-type">COUNTRY</span><span><b>{country.name}</b><small>{country.id === "cn" && normalizedQuery.includes("taiwan") ? "Includes Taiwan region · Asia" : `${country.continent} · geographic record`}</small></span></button>)}
      {sourceMatches.map((item) => <button key={item.id} onClick={() => onSource(item.id)}><span className="result-type source">SOURCE</span><span><b>{item.title}</b><small>{item.source} · {item.country}</small></span></button>)}
      {!countryMatches.length && !sourceMatches.length && <div className="search-empty">No matching geography or live source records.</div>}
    </div>
  );
}
