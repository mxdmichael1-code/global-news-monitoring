"use client";

import { ExternalLink, Inbox, RefreshCw } from "lucide-react";
import { continents } from "@/lib/mockData";
import { geometryCountryById } from "@/lib/geography";
import type { DashboardState } from "@/lib/dashboardState";
import type { LiveSearchRun, LiveSource } from "@/lib/dashboardApi";
import { displaySourceTopics, displaySourceType } from "@/lib/sourceClassification";

export function LiveSourceFeed({
  state,
  sources,
  runs,
  loading,
  onRefresh,
}: {
  state: DashboardState;
  sources: LiveSource[];
  runs: LiveSearchRun[];
  loading: boolean;
  onRefresh: () => void;
}) {
  const country = geometryCountryById.get(state.selectedCountryId || "");
  const continent = continents.find((item) => item.id === state.selectedContinentId);
  const visible = sources.filter((source) => {
    const normalizedCountry = source.country || (
      geometryCountryByName(source.continent) ? source.continent : undefined
    );
    if (country) return normalizedCountry === country.name;
    if (continent) {
      if (source.continent === continent.name) return true;
      return geometryCountryByName(normalizedCountry)?.continent === continent.name;
    }
    return true;
  });

  return (
    <section className="feed-panel panel live-source-feed" aria-label="Live API source registry">
      <div className="feed-tabs">
        <button className="active">Live Sources <small>{visible.length}</small></button>
        <button disabled>Search Runs <small>{runs.length}</small></button>
        <div className="feed-actions">
          <span>LIVE API · {country?.name || continent?.name || "Global"} · persisted registry</span>
          <button onClick={onRefresh} disabled={loading}><RefreshCw /> {loading ? "SYNCING" : "REFRESH"}</button>
        </div>
      </div>
      <div className="feed-header"><span>SOURCE</span><span>PROVIDER</span><span>GEOGRAPHY</span><span>CLASSIFICATION</span><span>UPDATED</span><span>STATUS</span></div>
      <div className="feed-scroll">
        {visible.length ? visible.slice(0, 100).map((source) => (
          <a className="feed-row live-source-row" href={source.url} target="_blank" rel="noreferrer" key={source.id}>
            <span className="signal-cell"><i className="severity info" /><span><b>{source.name}</b><small>{source.domain}</small></span></span>
            <span><b>{source.discoveryProvider || "API"}</b><small>search API</small></span>
            <span><b>{source.country || source.continent || "Unassigned"}</b><small>{source.language || "Language unknown"}</small></span>
            <span><b>{displaySourceType(source).replaceAll("_", " ")}</b><small>{displaySourceTopics(source)}</small></span>
            <span><b>{formatTime(source.updatedAt)}</b><small>Added {formatTime(source.createdAt)}</small></span>
            <span><b>{source.status}</b><small>{Math.round(source.reliabilityScore * 100)}% reliability <ExternalLink /></small></span>
          </a>
        )) : (
          <div className="feed-empty"><Inbox /><b>No live API sources in this scope</b><span>Run an enabled country search; persisted results will appear here.</span></div>
        )}
      </div>
      <div className="feed-pagination"><span>{visible.length.toLocaleString()} persisted source records · no demo rows</span></div>
    </section>
  );
}

function geometryCountryByName(name?: string) {
  if (!name) return undefined;
  return [...geometryCountryById.values()].find((country) => country.name === name);
}

function formatTime(value?: string) {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString([], { month: "short", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}
