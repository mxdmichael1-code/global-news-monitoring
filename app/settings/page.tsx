"use client";

/**
 * Intelligence configuration editor. It validates and normalizes operator-controlled weights,
 * persists to the governance API when live, and uses browser storage only as a labeled demo fallback.
 */
import { useEffect, useMemo, useState } from "react";
import {
  Aperture,
  AlertTriangle,
  BadgeDollarSign,
  Check,
  CheckCircle2,
  Database,
  Gauge,
  Globe2,
  Layers3,
  RotateCcw,
  Save,
  ShieldCheck,
  SlidersHorizontal,
  Target,
} from "lucide-react";
import {
  DataSourceBanner,
  GovernanceShell,
  SectionTitle,
} from "@/components/Governance/GovernanceShell";
import {
  demoConfiguration,
  getIntelligenceConfiguration,
  saveIntelligenceConfiguration,
  type IntelligenceConfiguration,
  type RetrievalMode,
} from "@/lib/governanceApi";
import "../governance.css";

type SourceState = "loading" | "live" | "demo";
const LOCAL_CONFIGURATION_KEY = "global-intelligence-local-governance-configuration-v1";

const focusOptions = [
  "Policy",
  "Investment",
  "Supply Chain",
  "Market entry",
  "Competitor movement",
  "Policy risk",
  "Supply-chain disruption",
  "Investment signals",
];

export default function IntelligenceControlCenter() {
  const [configuration, setConfiguration] = useState<IntelligenceConfiguration>(
    () => cloneConfiguration(demoConfiguration),
  );
  const [savedConfiguration, setSavedConfiguration] = useState<IntelligenceConfiguration>(
    () => cloneConfiguration(demoConfiguration),
  );
  const [sourceState, setSourceState] = useState<SourceState>("loading");
  const [sourceMessage, setSourceMessage] = useState<string>();
  const [saving, setSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState<string>();

  useEffect(() => {
    let active = true;
    getIntelligenceConfiguration().then((result) => {
      if (!active) return;
      let loadedConfiguration = {
        ...demoConfiguration,
        ...result.data,
        retrievalMode: result.data.retrievalMode || demoConfiguration.retrievalMode,
      };
      if (result.demo) {
        // A local draft may replace demo values, but never the backend-reported runtime safety mode.
        try {
          const localDraft = window.localStorage.getItem(LOCAL_CONFIGURATION_KEY);
          if (localDraft) {
            loadedConfiguration = {
              ...loadedConfiguration,
              ...(JSON.parse(localDraft) as IntelligenceConfiguration),
              retrievalMode: loadedConfiguration.retrievalMode,
            };
          }
        } catch {
          window.localStorage.removeItem(LOCAL_CONFIGURATION_KEY);
        }
      }
      setConfiguration(cloneConfiguration(loadedConfiguration));
      setSavedConfiguration(cloneConfiguration(loadedConfiguration));
      setSourceState(result.demo ? "demo" : "live");
      setSourceMessage(result.message);
    });
    return () => { active = false; };
  }, []);

  const regionTotal = useMemo(
    () => configuration.regions
      .filter((region) => region.enabled)
      .reduce((sum, region) => sum + region.weight, 0),
    [configuration.regions],
  );
  const budgetTotal = useMemo(
    () => configuration.budgets.reduce(
      (sum, budget) => sum + budget.monthlyLimit,
      0,
    ),
    [configuration.budgets],
  );
  const budgetUsed = useMemo(
    () => configuration.budgets.reduce(
      (sum, budget) => sum + budget.currentUsage,
      0,
    ),
    [configuration.budgets],
  );
  const allocationTotal = useMemo(
    () => configuration.budgets.reduce(
      (sum, budget) => sum + budget.allocationPercent,
      0,
    ),
    [configuration.budgets],
  );
  const industryTotal = useMemo(
    () => configuration.industries
      .filter((industry) => industry.enabled)
      .reduce((sum, industry) => sum + industry.weight, 0),
    [configuration.industries],
  );
  const budgetUsagePercent = safePercent(budgetUsed, budgetTotal);
  const budgetAvailablePercent = budgetTotal > 0 ? Math.max(0, 100 - budgetUsagePercent) : 0;
  const degenerateConfiguration = isDegenerateConfiguration(configuration);
  // Saving requires meaningful fields and three independently balanced allocation groups.
  const canSave = Boolean(configuration.objective.trim())
    && !degenerateConfiguration
    && Math.round(regionTotal) === 100
    && Math.round(industryTotal) === 100
    && Math.round(allocationTotal) === 100;

  function updateRegion(index: number, key: "weight" | "enabled", value: number | boolean) {
    setSaveMessage(undefined);
    setConfiguration((current) => ({
      ...current,
      regions: current.regions.map((region, regionIndex) => (
        regionIndex === index ? { ...region, [key]: value } : region
      )),
    }));
  }

  function updateIndustry(index: number, key: "weight" | "enabled", value: number | boolean) {
    setSaveMessage(undefined);
    setConfiguration((current) => ({
      ...current,
      industries: current.industries.map((industry, industryIndex) => (
        industryIndex === index ? { ...industry, [key]: value } : industry
      )),
    }));
  }

  function updateBudget(index: number, value: number) {
    setSaveMessage(undefined);
    setConfiguration((current) => ({
      ...current,
      budgets: current.budgets.map((budget, budgetIndex) => (
        budgetIndex === index ? { ...budget, allocationPercent: value } : budget
      )),
    }));
  }

  function normalizeRegions() {
    const enabled = configuration.regions.filter((region) => region.enabled);
    const currentTotal = enabled.reduce((sum, region) => sum + region.weight, 0);
    if (!enabled.length) return;
    setConfiguration((current) => {
      let assigned = 0;
      const lastEnabled = current.regions.findLastIndex((region) => region.enabled);
      // Give the final enabled row the rounding remainder so the result totals exactly 100.
      return {
        ...current,
        regions: current.regions.map((region, index) => {
          if (!region.enabled) return region;
          const normalized = index === lastEnabled
            ? 100 - assigned
            : Math.round((currentTotal > 0 ? region.weight / currentTotal : 1 / enabled.length) * 100);
          assigned += normalized;
          return { ...region, weight: Math.max(0, normalized) };
        }),
      };
    });
  }

  function normalizeBudget() {
    const currentTotal = configuration.budgets.reduce(
      (sum, budget) => sum + budget.allocationPercent,
      0,
    );
    if (!configuration.budgets.length) return;
    setConfiguration((current) => {
      let assigned = 0;
      // The last provider absorbs integer rounding drift from the proportional rows above it.
      return {
        ...current,
        budgets: current.budgets.map((budget, index) => {
          const normalized = index === current.budgets.length - 1
            ? 100 - assigned
            : Math.round(
              (currentTotal > 0 ? budget.allocationPercent / currentTotal : 1 / current.budgets.length) * 100,
            );
          assigned += normalized;
          return { ...budget, allocationPercent: Math.max(0, normalized) };
        }),
      };
    });
  }

  function normalizeIndustries() {
    const enabled = configuration.industries.filter((industry) => industry.enabled);
    const currentTotal = enabled.reduce((sum, industry) => sum + industry.weight, 0);
    if (!enabled.length) return;
    setConfiguration((current) => {
      let assigned = 0;
      const lastEnabled = current.industries.findLastIndex((industry) => industry.enabled);
      // Disabled industries keep their stored weights but do not participate in normalization.
      return {
        ...current,
        industries: current.industries.map((industry, index) => {
          if (!industry.enabled) return industry;
          const normalized = index === lastEnabled
            ? 100 - assigned
            : Math.round((currentTotal > 0 ? industry.weight / currentTotal : 1 / enabled.length) * 100);
          assigned += normalized;
          return { ...industry, weight: Math.max(0, normalized) };
        }),
      };
    });
  }

  function toggleFocus(focus: string) {
    setConfiguration((current) => ({
      ...current,
      focus: current.focus.includes(focus)
        ? current.focus.filter((item) => item !== focus)
        : [...current.focus, focus],
    }));
    setSaveMessage(undefined);
  }

  async function saveConfiguration() {
    if (!canSave || saving) return;
    setSaving(true);
    setSaveMessage(undefined);
    const result = await saveIntelligenceConfiguration(configuration);
    const persistedConfiguration = { ...configuration, ...result.data };
    if (result.demo) {
      // Offline saves are intentionally device-local and are surfaced as such in the status banner.
      window.localStorage.setItem(LOCAL_CONFIGURATION_KEY, JSON.stringify(persistedConfiguration));
    }
    setConfiguration(cloneConfiguration(persistedConfiguration));
    setSavedConfiguration(cloneConfiguration(persistedConfiguration));
    setSourceState(result.demo ? "demo" : "live");
    setSourceMessage(result.message);
    setSaveMessage(
      result.demo
        ? "Configuration saved in this browser only — the backend mutation failed and no backend record changed."
        : "Configuration saved to the governance backend.",
    );
    setSaving(false);
  }

  function resetDraft() {
    setConfiguration(cloneConfiguration(savedConfiguration));
    setSaveMessage(
      sourceState === "demo"
        ? "Demo draft restored to its last saved state."
        : "Unsaved changes discarded. The last live configuration was restored.",
    );
  }

  function restoreRecommendedDefaults() {
    setConfiguration(cloneConfiguration({
      ...demoConfiguration,
      retrievalMode: configuration.retrievalMode,
    }));
    setSaveMessage("Recommended defaults loaded as an unsaved draft. Review them, then choose Save configuration to persist deliberately.");
  }

  return (
    <GovernanceShell
      active="settings"
      systemState={sourceState}
      eyebrow="INTELLIGENCE STRATEGY / CONFIGURATION"
      title="Intelligence Control Center"
      description="Translate business intent into measurable collection priorities, source policy and retrieval spend."
      actions={(
        <>
          <button className="gov-button secondary" onClick={resetDraft}>
            <RotateCcw aria-hidden="true" /> Reset draft
          </button>
          <button
            className="gov-button primary"
            disabled={!canSave || saving}
            onClick={saveConfiguration}
          >
            {saving ? <Aperture className="gov-spin" aria-hidden="true" /> : <Save aria-hidden="true" />}
            {saving ? "Saving…" : "Save configuration"}
          </button>
        </>
      )}
    >
      <DataSourceBanner state={sourceState} message={sourceMessage} />
      {degenerateConfiguration && (
        <div className="gov-configuration-warning" role="alert">
          <AlertTriangle aria-hidden="true" />
          <span><b>INCOMPLETE LIVE CONFIGURATION DETECTED</b><small>The stored record contains placeholder or zero-budget values. It has not been overwritten automatically.</small></span>
          <button className="gov-button secondary" onClick={restoreRecommendedDefaults}><RotateCcw aria-hidden="true" /> Restore recommended defaults</button>
        </div>
      )}
      {saveMessage && (
        <div className={`gov-save-message ${sourceState}`} role="status">
          <CheckCircle2 aria-hidden="true" /> {saveMessage}
        </div>
      )}

      <div className="gov-settings-grid">
        <section className="gov-card gov-objective-card">
          <SectionTitle
            icon={<Target aria-hidden="true" />}
            title="Business objective"
            detail="The supervisor uses this as the north-star constraint"
            aside={<span className="gov-step">01 / STRATEGY</span>}
          />
          <div className="gov-card-body">
            <div className="gov-field-row">
              <label className="gov-field">
                <span>OBJECTIVE TYPE</span>
                <select
                  value={configuration.objectiveType}
                  onChange={(event) => setConfiguration({
                    ...configuration,
                    objectiveType: event.target.value,
                  })}
                >
                  <option>Market Expansion</option>
                  <option>Risk Monitoring</option>
                  <option>Competitive Intelligence</option>
                  <option>Supply-chain Resilience</option>
                  <option>Policy & Regulatory Watch</option>
                </select>
              </label>
              <div className="gov-objective-meta">
                <span><ShieldCheck aria-hidden="true" /> SUPERVISOR-BOUND</span>
                <small>All autonomous proposals cite this objective.</small>
              </div>
            </div>
            <label className="gov-field">
              <span>BUSINESS OUTCOME</span>
              <textarea
                maxLength={2000}
                value={configuration.objective}
                onChange={(event) => {
                  setConfiguration({ ...configuration, objective: event.target.value });
                  setSaveMessage(undefined);
                }}
                aria-describedby="objective-count"
              />
              <small id="objective-count" className="gov-character-count">
                {configuration.objective.length} / 2,000
              </small>
            </label>
            <fieldset className="gov-focus-fieldset">
              <legend>FOCUS SIGNALS</legend>
              <div className="gov-chip-row">
                {focusOptions.map((focus) => {
                  const selected = configuration.focus.includes(focus);
                  return (
                    <button
                      type="button"
                      key={focus}
                      className={selected ? "selected" : ""}
                      aria-pressed={selected}
                      onClick={() => toggleFocus(focus)}
                    >
                      {selected && <Check aria-hidden="true" />}{focus}
                    </button>
                  );
                })}
              </div>
            </fieldset>
          </div>
        </section>

        <section className="gov-card gov-region-card">
          <SectionTitle
            icon={<Globe2 aria-hidden="true" />}
            title="Geographic allocation"
            detail="Weighted share of monitoring attention"
            aside={(
              <span className={`gov-total ${Math.round(regionTotal) === 100 ? "valid" : "invalid"}`}>
                {regionTotal}% allocated
              </span>
            )}
          />
          <div className="gov-allocation-visual" aria-label="Geographic allocation matrix">
            {configuration.regions.map((region, index) => (
              <div
                className={`gov-region-block region-${index + 1} ${region.enabled ? "" : "disabled"}`}
                style={{ flexGrow: region.enabled ? Math.max(region.weight, 3) : 3 }}
                key={region.region}
              >
                <span>{region.region}</span><b>{region.enabled ? `${region.weight}%` : "OFF"}</b>
              </div>
            ))}
          </div>
          <div className="gov-priority-list">
            {configuration.regions.map((region, index) => (
              <div className={`gov-priority-row ${region.enabled ? "" : "disabled"}`} key={region.region}>
                <button
                  type="button"
                  className={`gov-toggle ${region.enabled ? "on" : ""}`}
                  aria-label={`${region.enabled ? "Disable" : "Enable"} ${region.region}`}
                  aria-pressed={region.enabled}
                  onClick={() => updateRegion(index, "enabled", !region.enabled)}
                ><i /></button>
                <span className="gov-priority-name"><b>{region.region}</b><small>REGION {String(index + 1).padStart(2, "0")}</small></span>
                <input
                  type="range"
                  min="0"
                  max="60"
                  value={region.weight}
                  disabled={!region.enabled}
                  aria-label={`${region.region} allocation weight`}
                  onChange={(event) => updateRegion(index, "weight", Number(event.target.value))}
                />
                <output>{region.weight}%</output>
              </div>
            ))}
          </div>
          {Math.round(regionTotal) !== 100 && (
            <div className="gov-validation-row">
              <span>Allocation must equal 100% before saving.</span>
              <button onClick={normalizeRegions}>Normalize to 100%</button>
            </div>
          )}
        </section>

        <section className="gov-card gov-industry-card">
          <SectionTitle
            icon={<Layers3 aria-hidden="true" />}
            title="Industry weights"
            detail="Weighted share of strategic-sector attention"
            aside={(
              <span className={`gov-total ${Math.round(industryTotal) === 100 ? "valid" : "invalid"}`}>
                {industryTotal}% allocated
              </span>
            )}
          />
          <div className="gov-priority-list industries">
            {configuration.industries.map((industry, index) => (
              <div className={`gov-priority-row ${industry.enabled ? "" : "disabled"}`} key={industry.industry}>
                <button
                  type="button"
                  className={`gov-toggle ${industry.enabled ? "on" : ""}`}
                  aria-label={`${industry.enabled ? "Disable" : "Enable"} ${industry.industry}`}
                  aria-pressed={industry.enabled}
                  onClick={() => updateIndustry(index, "enabled", !industry.enabled)}
                ><i /></button>
                <span className="gov-priority-name"><b>{industry.industry}</b><small>SECTOR ALLOCATION</small></span>
                <input
                  type="range"
                  min="0"
                  max="60"
                  value={industry.weight}
                  disabled={!industry.enabled}
                  aria-label={`${industry.industry} relevance weight`}
                  onChange={(event) => updateIndustry(index, "weight", Number(event.target.value))}
                />
                <output>{industry.weight}</output>
              </div>
            ))}
          </div>
          {Math.round(industryTotal) !== 100 && (
            <div className="gov-validation-row">
              <span>Industry allocation must equal 100% before saving.</span>
              <button onClick={normalizeIndustries}>Normalize to 100%</button>
            </div>
          )}
        </section>

        <section className="gov-card gov-source-card">
          <SectionTitle
            icon={<Database aria-hidden="true" />}
            title="Source preference"
            detail="Authority ordering for evidence retrieval"
            aside={<span className="gov-step">03 / SOURCES</span>}
          />
          <div className="gov-source-preferences">
            {configuration.sourcePreferences.map((source, index) => (
              <label key={source.sourceType}>
                <span><b>{sourceDisplayName(source.sourceType)}</b><small>{priorityLabel(source.priority)}</small></span>
                <input
                  type="range"
                  min="1"
                  max="5"
                  value={source.priority}
                  aria-label={`${source.sourceType} priority`}
                  onChange={(event) => setConfiguration((current) => ({
                    ...current,
                    sourcePreferences: current.sourcePreferences.map((item, itemIndex) => (
                      itemIndex === index
                        ? { ...item, priority: Number(event.target.value) }
                        : item
                    )),
                  }))}
                />
                <output>{source.priority}/5</output>
              </label>
            ))}
          </div>
          <div className="gov-source-legend"><span>1 · DISCOVERY ONLY</span><span>3 · STANDARD</span><span>5 · PRIMARY EVIDENCE</span></div>
        </section>

        <section className="gov-card gov-budget-card">
          <SectionTitle
            icon={<BadgeDollarSign aria-hidden="true" />}
            title="Retrieval budget"
            detail="Monthly provider envelope and live utilization"
            aside={(
              <span className={`gov-total ${Math.round(allocationTotal) === 100 ? "valid" : "invalid"}`}>
                {allocationTotal}% assigned
              </span>
            )}
          />
          <div className="gov-budget-summary">
            <div
              className="gov-budget-ring"
              style={{
                background: `conic-gradient(#33c6e8 ${budgetUsagePercent}%, #132934 0)`,
              }}
              role="img"
              aria-label={`${budgetUsagePercent} percent of monthly budget used`}
            >
              <span><b>{budgetUsagePercent}%</b><small>UTILIZED</small></span>
            </div>
            <div className="gov-budget-stat"><span>MONTHLY LIMIT</span><b>{currency(budgetTotal)}</b><small>across {configuration.budgets.length} providers</small></div>
            <div className="gov-budget-stat"><span>CURRENT USAGE</span><b>{currency(budgetUsed)}</b><small>reported by the current configuration</small></div>
            <div className="gov-budget-stat remaining"><span>AVAILABLE</span><b>{currency(Math.max(0, budgetTotal - budgetUsed))}</b><small>{budgetAvailablePercent}% uncommitted</small></div>
          </div>
          <div className="gov-budget-table" role="table" aria-label="Retrieval budget allocation">
            <div className="gov-budget-table-head" role="row">
              <span>PROVIDER</span><span>USAGE</span><span>MONTHLY LIMIT</span><span>ALLOCATION</span>
            </div>
            {configuration.budgets.map((budget, index) => {
              const usagePercent = safePercent(budget.currentUsage, budget.monthlyLimit);
              return (
                <div className="gov-budget-row" role="row" key={budget.provider}>
                  <span><b>{providerDisplayName(budget.provider)}</b><small>PRIORITY {budget.priority}</small></span>
                  <span className="gov-usage-cell"><i><em style={{ width: `${usagePercent}%` }} /></i><small>{usagePercent}% · {currency(budget.currentUsage)}</small></span>
                  <span><b>{currency(budget.monthlyLimit)}</b><small>{currency(budget.monthlyLimit - budget.currentUsage)} remaining</small></span>
                  <span className="gov-allocation-cell">
                    <input
                      type="range"
                      min="0"
                      max="70"
                      value={budget.allocationPercent}
                      aria-label={`${budget.provider} budget allocation`}
                      onChange={(event) => updateBudget(index, Number(event.target.value))}
                    />
                    <output>{budget.allocationPercent}%</output>
                  </span>
                </div>
              );
            })}
          </div>
          {Math.round(allocationTotal) !== 100 && (
            <div className="gov-validation-row">
              <span>Provider allocation must equal 100% before saving.</span>
              <button onClick={normalizeBudget}>Normalize to 100%</button>
            </div>
          )}
        </section>

        <section className="gov-card gov-retrieval-card">
          <SectionTitle
            icon={<Gauge aria-hidden="true" />}
            title="Retrieval policy"
            detail="Current collection boundary and configurable autonomy limits"
            aside={<span className="gov-step">04 / SAFETY BOUNDARY</span>}
          />
          <div className="gov-mode-grid">
            <ModeCard
              mode="API_ONLY"
              selected={configuration.retrievalMode === "API_ONLY"}
              title="API only"
              detail="Use compliant search APIs and public metadata. Crawler actions remain blocked."
            />
            <ModeCard
              mode="API_AND_CRAWLER"
              selected={configuration.retrievalMode === "API_AND_CRAWLER"}
              title="API + approved crawler"
              detail="Permit preflight-qualified retrieval when robots and public access checks pass."
            />
          </div>
          <div className="gov-mode-readonly">
            READ-ONLY ENVIRONMENT CONTROL · Change <code>SOURCE_INTEL_RETRIEVAL_MODE</code> and restart the service to switch modes. Saving this page never changes the runtime safety boundary.
          </div>
          <label className="gov-exploration-control">
            <span>
              <b><SlidersHorizontal aria-hidden="true" /> EXPLORATION BALANCE</b>
              <small>Reserve budget for discovering adjacent topics beyond the configured focus.</small>
            </span>
            <input
              type="range"
              min="0"
              max="100"
              value={Math.round(configuration.explorationRatio * 100)}
              aria-label="Exploration percentage"
              onChange={(event) => setConfiguration({
                ...configuration,
                explorationRatio: Number(event.target.value) / 100,
              })}
            />
            <output>{Math.round(configuration.explorationRatio * 100)}% explore</output>
          </label>
          <div className="gov-approval-control">
            <span><b>SUPERVISOR AUTO-APPROVAL</b><small>Automatically approve proposals below configured risk and cost thresholds.</small></span>
            <button
              type="button"
              className={`gov-toggle large ${configuration.supervisorAutoApprove ? "on" : ""}`}
              role="switch"
              aria-checked={configuration.supervisorAutoApprove}
              onClick={() => setConfiguration({
                ...configuration,
                supervisorAutoApprove: !configuration.supervisorAutoApprove,
              })}
            ><i /><span>{configuration.supervisorAutoApprove ? "ON" : "OFF"}</span></button>
          </div>
        </section>
      </div>

      <div className="gov-sticky-save">
        <span>
          <ShieldCheck aria-hidden="true" />
          <span><b>{canSave ? "CONFIGURATION VALID" : "ACTION REQUIRED"}</b><small>{canSave ? "All allocations balance and the objective is defined." : "Balance geographic, industry and provider allocations to 100%."}</small></span>
        </span>
        <button className="gov-button primary" disabled={!canSave || saving} onClick={saveConfiguration}>
          <Save aria-hidden="true" /> {saving ? "Saving…" : "Save to backend"}
        </button>
      </div>
    </GovernanceShell>
  );
}

function ModeCard({
  mode,
  selected,
  title,
  detail,
}: {
  mode: RetrievalMode;
  selected: boolean;
  title: string;
  detail: string;
}) {
  return (
    <div
      className={`gov-mode-option ${selected ? "selected" : ""}`}
      role="radio"
      aria-checked={selected}
      aria-disabled="true"
      aria-label={`${title}: ${selected ? "current environment mode" : "inactive environment mode"}`}
      tabIndex={0}
      data-mode={mode}
    >
      <span className="gov-radio"><i /></span>
      <span><b>{title}</b><small>{detail}</small></span>
    </div>
  );
}

function priorityLabel(priority: number) {
  return ["", "EXPLORATORY", "SECONDARY", "STANDARD", "PREFERRED", "PRIMARY"][priority];
}

function sourceDisplayName(sourceType: string) {
  const labels: Record<string, string> = {
    government: "Government & regulators",
    company: "Company primary sources",
    research: "Research institutions",
    media: "Major news media",
    industry_association: "Industry associations",
    social_media: "Social media",
  };
  return labels[sourceType] || titleCase(sourceType);
}

function providerDisplayName(provider: string) {
  const labels: Record<string, string> = {
    search_api: "Search APIs",
    translation: "Translation",
    public_filings: "Public filings",
    enrichment: "Enrichment",
  };
  return labels[provider] || titleCase(provider);
}

function titleCase(value: string) {
  return value.replace(/_/g, " ").replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function currency(value: number) {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: 0,
  }).format(value);
}

function cloneConfiguration(configuration: IntelligenceConfiguration) {
  return JSON.parse(JSON.stringify(configuration)) as IntelligenceConfiguration;
}

function safePercent(value: number, total: number) {
  if (!Number.isFinite(value) || !Number.isFinite(total) || total <= 0) return 0;
  return Math.max(0, Math.min(100, Math.round((value / total) * 100)));
}

function isDegenerateConfiguration(configuration: IntelligenceConfiguration) {
  const placeholder = (value: string) => value.trim().toLowerCase() === "string";
  return placeholder(configuration.objective)
    || placeholder(configuration.objectiveType)
    || configuration.regions.length === 0
    || configuration.industries.length === 0
    || configuration.budgets.length === 0
    || configuration.regions.some((region) => placeholder(region.region))
    || configuration.industries.some((industry) => placeholder(industry.industry))
    || configuration.budgets.some((budget) => placeholder(budget.provider) || budget.monthlyLimit <= 0);
}
