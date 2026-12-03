"use client";

import { Activity, AlertTriangle, BarChart3, Bot, Database } from "lucide-react";
import { continents } from "@/lib/mockData";
import { geometryCountries, geometryCountryById } from "@/lib/geography";
import { getEffectiveCountryConfig, type DashboardState } from "@/lib/dashboardState";
import type { LiveDashboardSnapshot, LiveSource } from "@/lib/dashboardApi";
import type { CountrySearchProgress } from "@/lib/countrySearchAgents";
import { displaySourceType } from "@/lib/sourceClassification";

export function IntelligencePanel({
  state,
  snapshot,
  progress,
}: {
  state: DashboardState;
  snapshot?: LiveDashboardSnapshot;
  progress: CountrySearchProgress[];
}) {
  const continent = continents.find((item) => item.id === state.selectedContinentId);
  const country = geometryCountryById.get(state.selectedCountryId || "");
  const scopedSources = (snapshot?.sources || []).filter((source) => sourceMatches(source, country?.name, continent?.name));
  const scopedProgress = progress.filter((item) => {
    if (country) return item.countryId === country.id;
    if (continent) return geometryCountryById.get(item.countryId)?.continent === continent.name;
    return true;
  });
  const completed = scopedProgress.filter((item) => item.phase === "completed").length;
  const active = scopedProgress.filter((item) => ["searching", "reviewing", "deepening"].includes(item.phase)).length;
  const failed = scopedProgress.filter((item) => item.phase === "failed").length;
  const title = country?.name || continent?.name || "Worldwide activity";
  const configured = country
    ? Number(getEffectiveCountryConfig(state, country.id).enabled)
    : continent
      ? geometryCountries.filter((item) => item.continent === continent.name && getEffectiveCountryConfig(state, item.id).enabled).length
      : geometryCountries.filter((item) => getEffectiveCountryConfig(state, item.id).enabled).length;
  const recentAgents = snapshot?.agents.filter((agent) => agent.status !== "waiting").slice(0, 5) || [];

  return (
    <aside className="right-rail panel" aria-label="Live context intelligence">
      <div className="panel-heading"><span><BarChart3 /> Context intelligence</span><small>LIVE · {state.mapLevel.toUpperCase()}</small></div>
      <div className="context-head"><small>LIVE API COVERAGE</small><h2>{title}</h2><p>{snapshot ? `Synced ${formatTime(snapshot.loadedAt)}` : "Waiting for backend snapshot"}</p></div>
      <MetricGrid values={[
        [scopedSources.length, "Source records"],
        [scopedProgress.reduce((sum, item) => sum + item.results, 0), "API results this wave"],
        [completed, "Countries completed"],
        [configured, "Countries enabled"],
        [active, "Countries active"],
        [failed, "Countries failed"],
      ]} />
      <section className="context-section">
        <div className="section-title"><span>Functional agents</span><small><Bot /> LIVE STATE</small></div>
        {recentAgents.length ? recentAgents.map((agent) => (
          <div className="signal-list-row" key={agent.agent}><span>{agentName(agent.agent)}</span><small>{agent.status} · {agent.currentTask}</small></div>
        )) : <EmptyRow text="No live agent activity recorded yet" />}
      </section>
      <section className="context-section">
        <div className="section-title"><span>Newest persisted sources</span><small>REGISTRY</small></div>
        {scopedSources.length ? scopedSources.slice(0, 6).map((source) => (
          <div className="signal-list-row" key={source.id}><span>{source.name}</span><small>{source.country || source.continent || "Unassigned"} · {displaySourceType(source).replaceAll("_", " ")}</small></div>
        )) : <EmptyRow text="No live sources in this scope" />}
      </section>
      {failed > 0 && (
        <section className="context-section coverage-alerts"><div className="section-title"><span>Requires attention</span><small><AlertTriangle /> LIVE</small></div><div><i className="warn" /><span>{failed} country search{failed === 1 ? "" : "es"} failed in the current wave</span></div></section>
      )}
    </aside>
  );
}

function MetricGrid({ values }: { values: (string | number)[][] }) {
  return <div className="context-metrics">{values.map(([value, label]) => <div key={String(label)}><span><Database />{label}</span><b>{value}</b></div>)}</div>;
}

function EmptyRow({ text }: { text: string }) {
  return <div className="signal-list-row"><span>{text}</span><small><Activity /> Waiting for real data</small></div>;
}

function sourceMatches(source: LiveSource, country?: string, continent?: string) {
  const normalizedCountry = source.country || (geometryCountries.some((item) => item.name === source.continent) ? source.continent : undefined);
  if (country) return normalizedCountry === country;
  if (continent) return source.continent === continent || geometryCountries.some((item) => item.name === normalizedCountry && item.continent === continent);
  return true;
}

function agentName(value: string) {
  return value.split("_").map((part) => part.charAt(0).toUpperCase() + part.slice(1)).join(" ");
}

function formatTime(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}
