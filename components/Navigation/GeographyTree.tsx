"use client";

/** Geographic navigation, inheritance summaries, and country search controls. */
import { useEffect, useMemo, useRef, useState } from "react";
import {
  BookmarkCheck,
  ChevronRight,
  Crosshair,
  Globe2,
  MapPin,
  Play,
  Plus,
  Repeat2,
  RotateCcw,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { continents, type SearchMode } from "@/lib/mockData";
import {
  countryMatchesQuery,
  geometryCountries,
  geometryCountryById,
} from "@/lib/geography";
import {
  getContinentConfigurationSummary,
  getEffectiveCountryConfig,
  getInheritedCountryConfig,
  hasCountryPolicyException,
  type CountrySearchConfiguration,
  type CustomGeographicScope,
  type DashboardAction,
  type DashboardState,
} from "@/lib/dashboardState";
import { statusText } from "@/components/Map/WorldMap";
import type { CountrySearchProgress } from "@/lib/countrySearchAgents";
import {
  getSubnationalRegions,
  hasSubnationalCoverage,
} from "@/lib/subnationalRegions";

const customScopeTypes: Array<{
  value: CustomGeographicScope["type"];
  label: string;
}> = [
  { value: "auditor_offices", label: "Auditor offices" },
  { value: "customs_offices", label: "Customs offices" },
  { value: "regulatory_district", label: "Regulatory district" },
  { value: "historical_region", label: "Historical region" },
  { value: "custom", label: "Other geographic set" },
];

export function GeographyTree({
  state,
  dispatch,
  onRunSearch,
  sourceCounts = {},
  progress = [],
}: {
  state: DashboardState;
  dispatch: React.Dispatch<DashboardAction>;
  onRunSearch: (
    countryId: string,
    config: CountrySearchConfiguration,
  ) => void;
  sourceCounts?: Record<string, number>;
  progress?: CountrySearchProgress[];
}) {
  const [query, setQuery] = useState("");
  const [mappedOnly, setMappedOnly] = useState(false);
  const [editingCountryId, setEditingCountryId] = useState<string | null>(null);
  const treeRef = useRef<HTMLElement>(null);
  const selectedContinent = continents.find(
    (continent) => continent.id === state.selectedContinentId,
  );
  const selectedCountry = geometryCountryById.get(
    state.selectedCountryId || "",
  );
  const countryList = useMemo(
    () =>
      selectedContinent
        ? geometryCountries
            .filter(
              (country) => country.continent === selectedContinent.name,
            )
            .sort((left, right) => left.name.localeCompare(right.name))
        : [],
    [selectedContinent],
  );
  const mappedCountryIds = useMemo(() => new Set(
    Object.entries(state.searchConfiguration.countries)
      .filter(([, config]) => config.enabled && config.inDefaultMapping)
      .map(([countryId]) => countryId),
  ), [state.searchConfiguration.countries]);
  const visibleCountryList = mappedOnly
    ? countryList.filter((country) => mappedCountryIds.has(country.id))
    : countryList;
  const matches = useMemo(
    () =>
      query.trim().length > 1
        ? geometryCountries
            .filter((country) => countryMatchesQuery(country, query))
            .slice(0, 10)
        : [],
    [query],
  );

  // The selected continent is always the first branch below Global, even if
  // the operator previously scrolled deep into another continent.
  useEffect(() => {
    treeRef.current?.scrollTo({ top: 0, behavior: "smooth" });
  }, [state.selectedContinentId, state.mapLevel]);

  return (
    <>
      <aside className="left-rail panel">
        <div className="panel-heading">
          <span><SlidersHorizontal /> Geographic index</span>
          <small>LIVE · {state.mapLevel.toUpperCase()}</small>
        </div>
        <label className="geo-search">
          <Search />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Find any country…"
            aria-label="Search geographic index"
          />
        </label>
        <div className="mapping-summary-bar">
          <span><BookmarkCheck /><b>{mappedCountryIds.size}</b> countries in the next routine search</span>
          <button className={mappedOnly ? "active" : ""} onClick={() => setMappedOnly((value) => !value)} disabled={!mappedCountryIds.size}>
            {mappedOnly ? "SHOW ALL" : "SHOW SELECTED"}
          </button>
          <button className="clear" onClick={() => dispatch({ type: "CLEAR_DEFAULT_MAPPING" })} disabled={!mappedCountryIds.size}>CLEAR</button>
        </div>
        {matches.length > 0 && (
          <div className="geo-search-results">
            {matches.map((country) => (
              <button
                key={country.id}
                onClick={() => {
                  dispatch({ type: "NAVIGATE_COUNTRY", countryId: country.id });
                  setQuery("");
                }}
              >
                <MapPin />
                <span>
                  <b>{country.name}</b>
                  <small>
                    {country.id === "cn" &&
                    query.toLowerCase().includes("taiwan")
                      ? "Includes Taiwan region"
                      : country.continent}
                  </small>
                </span>
                <ChevronRight />
              </button>
            ))}
          </div>
        )}
        <nav
          ref={treeRef}
          className={`focused-tree ${state.mapLevel === "world" ? "" : "focused-continent"}`}
          aria-label="Geographic hierarchy"
        >
          <button
            className={`geo-root ${state.mapLevel === "world" ? "selected" : ""}`}
            onClick={() => dispatch({ type: "NAVIGATE_WORLD" })}
          >
            <span><Globe2 /> GLOBAL</span>
            <small>6 continent groups</small>
          </button>
          {state.mapLevel === "world" ? (
            continents.map((continent) => (
              <ContinentRow
                key={continent.id}
                continentId={continent.id}
                state={state}
                dispatch={dispatch}
                sourceCounts={sourceCounts}
                progress={progress}
              />
            ))
          ) : (
            selectedContinent && (
              <div className="active-branch">
                <ContinentRow
                  continentId={selectedContinent.id}
                  state={state}
                  dispatch={dispatch}
                  sourceCounts={sourceCounts}
                  progress={progress}
                />
                {state.mapLevel === "continent" && (
                  <>
                    <div className="continent-mapping-toolbar">
                      <span>{visibleCountryList.length} shown · {countryList.filter((country) => mappedCountryIds.has(country.id)).length}/{countryList.length} selected</span>
                      <button onClick={() => dispatch({ type: "SET_CONTINENT_MAPPING", continentId: selectedContinent.id, enabled: true })}>SELECT ALL</button>
                      <button onClick={() => dispatch({ type: "SET_CONTINENT_MAPPING", continentId: selectedContinent.id, enabled: false })}>CLEAR CONTINENT</button>
                    </div>
                  <div className="country-list expanded">
                    {visibleCountryList.map((country) => (
                      <CountryRow
                        key={country.id}
                        countryId={country.id}
                        state={state}
                        dispatch={dispatch}
                        sourceCounts={sourceCounts}
                        progress={progress}
                        editing={editingCountryId === country.id}
                        onConfigure={() =>
                          setEditingCountryId(
                            editingCountryId === country.id ? null : country.id,
                          )
                        }
                      />
                    ))}
                    {!visibleCountryList.length && <div className="country-list-empty">No selected countries in this continent.</div>}
                  </div>
                  </>
                )}
                {state.mapLevel === "country" && selectedCountry && (
                  <div className="country-focus">
                    <CountryRow
                      countryId={selectedCountry.id}
                      state={state}
                      dispatch={dispatch}
                      sourceCounts={sourceCounts}
                      progress={progress}
                      editing={editingCountryId === selectedCountry.id}
                      onConfigure={() =>
                        setEditingCountryId(
                          editingCountryId === selectedCountry.id
                            ? null
                            : selectedCountry.id,
                        )
                      }
                    />
                    <RegionResults countryId={selectedCountry.id} state={state} />
                  </div>
                )}
              </div>
            )
          )}
        </nav>
      </aside>
      {editingCountryId && (
        <CountrySearchDrawer
          countryId={editingCountryId}
          state={state}
          dispatch={dispatch}
          onRunSearch={onRunSearch}
          onClose={() => setEditingCountryId(null)}
        />
      )}
    </>
  );
}

function ContinentRow({
  continentId,
  state,
  dispatch,
  sourceCounts,
  progress,
}: {
  continentId: string;
  state: DashboardState;
  dispatch: React.Dispatch<DashboardAction>;
  sourceCounts: Record<string, number>;
  progress: CountrySearchProgress[];
}) {
  const continent = continents.find((item) => item.id === continentId)!;
  const members = geometryCountries.filter((item) => item.continent === continent.name);
  const liveProgress = progress.filter((item) => geometryCountryById.get(item.countryId)?.continent === continent.name);
  const liveStatus = aggregateStatus(liveProgress, members.some((item) => getEffectiveCountryConfig(state, item.id).enabled));
  const sourceCount = members.reduce((sum, item) => sum + (sourceCounts[item.name] || 0), 0);
  const config = state.searchConfiguration.regions[continent.id];
  const summary = getContinentConfigurationSummary(state, continent.id);
  const modeValue = summary.status === "customized" ? "customized" : summary.mode;
  const frequencyLabel =
    summary.status === "customized"
      ? `Customized · ${summary.exceptionCount} country exception${summary.exceptionCount === 1 ? "" : "s"}`
      : summary.status === "off"
        ? ""
        : summary.frequency;

  function standardizeMode(mode: SearchMode) {
    dispatch({
      type: "SET_REGION_CONFIG",
      regionId: continent.id,
      config: { ...config, mode, enabled: mode !== "off" },
    });
  }

  return (
    <div
      className={`continent-index-row ${state.selectedContinentId === continent.id ? "selected" : ""} ${summary.status}`}
    >
      <button
        className="continent-nav"
        onClick={() =>
          dispatch({ type: "NAVIGATE_CONTINENT", continentId: continent.id })
        }
      >
        <ChevronRight />
        <span>
          <b>{continent.name}</b>
          <small>
            <i
              className={`status-icon ${summary.enabled ? liveStatus : "disabled"}`}
            />
            {statusText(summary.enabled ? liveStatus : "disabled")} · {sourceCount} live sources
          </small>
        </span>
      </button>
      <div className="index-config">
        <button
          className={`mini-toggle ${summary.enabled ? "on" : ""}`}
          aria-label={`${summary.enabled ? "Disable" : "Enable"} ${continent.name}`}
          aria-pressed={summary.enabled}
          onClick={() =>
            dispatch({
              type: "SET_CONTINENT_MAPPING",
              continentId: continent.id,
              enabled: !summary.enabled,
            })
          }
        >
          <i />
        </button>
        <select
          aria-label={`${continent.name} search mode`}
          value={modeValue}
          onChange={(event) => {
            if (event.target.value !== "customized") {
              standardizeMode(event.target.value as SearchMode);
            }
          }}
        >
          {summary.status === "customized" && (
            <option value="customized">Customized</option>
          )}
          <option value="full">Full</option>
          <option value="standard">Standard</option>
          <option value="lightweight">Light</option>
          <option value="off">Off</option>
        </select>
      </div>
      <div className="index-frequency">{frequencyLabel}</div>
    </div>
  );
}

function CountryRow({
  countryId,
  state,
  dispatch,
  editing,
  onConfigure,
  sourceCounts,
  progress,
}: {
  countryId: string;
  state: DashboardState;
  dispatch: React.Dispatch<DashboardAction>;
  editing: boolean;
  onConfigure: () => void;
  sourceCounts: Record<string, number>;
  progress: CountrySearchProgress[];
}) {
  const country = geometryCountryById.get(countryId)!;
  const effective = getEffectiveCountryConfig(state, countryId);
  const policyException = hasCountryPolicyException(state, countryId);
  const liveProgress = progress.find((item) => item.countryId === countryId);
  const displayStatus = effective.enabled ? progressStatus(liveProgress) : "disabled";
  const exceptionLabel = policyException
    ? effective.enabled
      ? `Customized · ${effective.frequency}`
      : "Customized · Off"
    : null;

  return (
    <div className={`country-index-item ${editing ? "configuring" : ""}`}>
      <div className="country-row-shell">
        <button
          className={`country-row ${state.selectedCountryId === countryId ? "selected" : ""}`}
          onClick={() => dispatch({ type: "NAVIGATE_COUNTRY", countryId })}
        >
          <i className={`status-icon ${displayStatus}`} />
          <span>
            <b>{country.name}</b>
            <small>
              {statusText(displayStatus)}
              {exceptionLabel && <em>{exceptionLabel}</em>}
            </small>
          </span>
          <strong>{sourceCounts[country.name] || 0}</strong>
          <ChevronRight />
        </button>
        <button
          className={`country-mini-toggle ${effective.enabled ? "on" : ""}`}
          aria-label={`${effective.enabled ? "Disable" : "Enable"} search for ${country.name}`}
          aria-pressed={effective.enabled}
          title={`${effective.enabled ? "Disable" : "Enable"} next-run search`}
          onClick={() =>
            dispatch({
              type: "SET_COUNTRY_CONFIG",
              countryId,
              config: {
                ...effective,
                inDefaultMapping: true,
                enabled: !effective.enabled,
                mode: effective.enabled
                  ? "off"
                  : effective.mode === "off"
                    ? "standard"
                    : effective.mode,
              },
            })
          }
        >
          <i />
        </button>
        <button
          className={`country-config-button ${editing ? "active" : ""} ${effective.inDefaultMapping ? "mapped" : ""}`}
          aria-label={`Configure geographic scope for ${country.name}`}
          aria-pressed={editing}
          title={effective.inDefaultMapping ? "Saved in default search mapping" : "Configure country exception and geographic scope"}
          onClick={onConfigure}
        >
          <Crosshair />
        </button>
      </div>
    </div>
  );
}

function CountrySearchDrawer({
  countryId,
  state,
  dispatch,
  onRunSearch,
  onClose,
}: {
  countryId: string;
  state: DashboardState;
  dispatch: React.Dispatch<DashboardAction>;
  onRunSearch: (
    countryId: string,
    config: CountrySearchConfiguration,
  ) => void;
  onClose: () => void;
}) {
  const country = geometryCountryById.get(countryId)!;
  const initial = getEffectiveCountryConfig(state, countryId);
  const inherited = getInheritedCountryConfig(state, countryId);
  const [config, setConfig] = useState<CountrySearchConfiguration>(() => ({
    ...initial,
    regionIds: [...initial.regionIds],
    customScopes: [...initial.customScopes],
  }));
  const [customName, setCustomName] = useState("");
  const [customType, setCustomType] =
    useState<CustomGeographicScope["type"]>("auditor_offices");
  const regions = getSubnationalRegions(countryId);
  const regional = hasSubnationalCoverage(countryId);
  const hasOverride = Boolean(state.searchConfiguration.countries[countryId]);
  const policyException = hasCountryPolicyException(state, countryId);

  function commit(value: CountrySearchConfiguration) {
    dispatch({ type: "SET_COUNTRY_CONFIG", countryId, config: value });
  }

  function updateConfig(value: CountrySearchConfiguration, autoMap = true) {
    const next = { ...value, inDefaultMapping: autoMap ? true : value.inDefaultMapping };
    setConfig(next);
    commit(next);
  }

  function toggleRegion(id: string) {
    const selected = config.regionIds.includes(id);
    const next = selected
      ? config.regionIds.filter((item) => item !== id)
      : [...config.regionIds, id];
    updateConfig({
      ...config,
      scope:
        next.length === 1 && next[0] === "national" && !config.customScopes.length
          ? "national"
          : "regions",
      regionIds: next.length ? next : ["national"],
    });
  }

  function addCustomScope() {
    const name = customName.trim().slice(0, 80);
    if (!name) return;
    const id = `custom-${Date.now().toString(36)}`;
    updateConfig({
      ...config,
      scope: "regions",
      customScopes: [...config.customScopes, { id, name, type: customType }],
    });
    setCustomName("");
  }

  function removeCustomScope(id: string) {
    const customScopes = config.customScopes.filter((scope) => scope.id !== id);
    updateConfig({
      ...config,
      customScopes,
      scope:
        customScopes.length ||
        config.regionIds.some((regionId) => regionId !== "national")
          ? "regions"
          : "national",
    });
  }

  function run(value: CountrySearchConfiguration) {
    commit(value);
    onRunSearch(countryId, value);
    onClose();
  }

  return (
    <div
      className="drawer-backdrop country-search-backdrop"
      onMouseDown={(event) => event.target === event.currentTarget && onClose()}
    >
      <aside
        className="country-search-drawer"
        role="dialog"
        aria-modal="true"
        aria-label={`Configure search for ${country.name}`}
      >
        <header>
          <div>
            <span className="eyebrow">GEOGRAPHIC SEARCH CONTROL</span>
            <h2>{country.name}</h2>
            <p>Use the continent policy or create one explicit country exception.</p>
          </div>
          <button onClick={onClose} aria-label="Close country configuration"><X /></button>
        </header>
        <div className="country-search-body">
          <section className="search-activation-card">
            <div>
              <i className={`status-icon ${config.enabled ? "complete" : "disabled"}`} />
              <span>
                <b>{policyException ? "Country exception" : config.inDefaultMapping ? "Saved default mapping" : "Following continent policy"}</b>
                <small>
                  {config.enabled
                    ? `${config.mode} collection · ${config.frequency}`
                    : "Off for future runs"}
                </small>
              </span>
            </div>
            {hasOverride && (
              <button
                className="inheritance-reset"
                onClick={() => {
                  dispatch({ type: "CLEAR_COUNTRY_CONFIG", countryId });
                  setConfig({
                    ...inherited,
                    regionIds: [...inherited.regionIds],
                    customScopes: [],
                  });
                }}
              >
                <RotateCcw /> USE CONTINENT DEFAULTS
              </button>
            )}
            <button
              className={`large-toggle ${config.enabled ? "on" : ""}`}
              aria-label={`${config.enabled ? "Disable" : "Enable"} search for ${country.name}`}
              aria-pressed={config.enabled}
              onClick={() =>
                updateConfig({
                  ...config,
                  enabled: !config.enabled,
                  mode: config.enabled
                    ? "off"
                    : config.mode === "off"
                      ? "standard"
                      : config.mode,
                })
              }
            >
              <i /><span>{config.enabled ? "ON" : "OFF"}</span>
            </button>
          </section>
          <label className="default-mapping-control">
            <input
              type="checkbox"
              checked={config.inDefaultMapping}
              onChange={(event) => updateConfig({
                ...config,
                inDefaultMapping: event.target.checked,
                enabled: event.target.checked ? true : config.enabled,
                mode: event.target.checked && config.mode === "off" ? "standard" : config.mode,
              }, false)}
            />
            <BookmarkCheck />
            <span>
              <b>DEFAULT SEARCH MAPPING</b>
              <small>{config.inDefaultMapping ? "Included automatically whenever you choose Run Search" : "Not included in routine searches; you can still run it once"}</small>
            </span>
          </label>
          <section className="drawer-config-section">
            <div className="drawer-section-title">
              <span>01 · COLLECTION PROFILE</span>
              <small>Depth and desired cadence</small>
            </div>
            <div className="drawer-fields">
              <label>
                <span>SEARCH MODE</span>
                <select
                  aria-label={`${country.name} search mode`}
                  value={config.mode}
                  onChange={(event) =>
                    updateConfig({
                      ...config,
                      mode: event.target.value as CountrySearchConfiguration["mode"],
                      enabled: event.target.value !== "off",
                    })
                  }
                >
                  <option value="full">Full — broad local coverage</option>
                  <option value="standard">Standard — primary sources</option>
                  <option value="lightweight">Lightweight — major sources only</option>
                  <option value="off">Off</option>
                </select>
              </label>
              <label>
                <span>DESIRED CADENCE</span>
                <select
                  aria-label={`${country.name} desired strategy cadence`}
                  value={config.frequency}
                  onChange={(event) =>
                    updateConfig({ ...config, frequency: event.target.value })
                  }
                >
                  {["Manual", "Every 6 hours", "Every 12 hours", "Every 24 hours", "Weekly"].map(
                    (value) => <option key={value}>{value}</option>,
                  )}
                </select>
              </label>
            </div>
          </section>
          <section className="drawer-config-section">
            <div className="drawer-section-title">
              <span>02 · GEOGRAPHIC SCOPE</span>
              <small>
                {regional
                  ? `${config.regionIds.length + config.customScopes.length} selected`
                  : `${config.customScopes.length} custom sets`}
              </small>
            </div>
            <div className="drawer-region-grid">
              {regions.map((region) => (
                <label
                  className={config.regionIds.includes(region.id) ? "selected" : ""}
                  key={region.id}
                >
                  <input
                    type="checkbox"
                    checked={config.regionIds.includes(region.id)}
                    onChange={() => toggleRegion(region.id)}
                  />
                  <span><b>{region.name}</b><small>{region.type}</small></span>
                </label>
              ))}
            </div>
            <div className="custom-scope-builder">
              <div>
                <select
                  aria-label="Custom geographic set type"
                  value={customType}
                  onChange={(event) =>
                    setCustomType(event.target.value as CustomGeographicScope["type"])
                  }
                >
                  {customScopeTypes.map((type) => (
                    <option key={type.value} value={type.value}>{type.label}</option>
                  ))}
                </select>
                <input
                  aria-label="Custom geographic set name"
                  value={customName}
                  maxLength={80}
                  placeholder="e.g. Northern audit office network"
                  onChange={(event) => setCustomName(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") {
                      event.preventDefault();
                      addCustomScope();
                    }
                  }}
                />
                <button disabled={!customName.trim()} onClick={addCustomScope}>
                  <Plus /> ADD SCOPE
                </button>
              </div>
              <small>Labels only: adding a scope never executes a URL or bypasses source-access rules.</small>
              {config.customScopes.map((scope) => (
                <div className="custom-scope-row" key={scope.id}>
                  <span>
                    <b>{scope.name}</b>
                    <small>{customScopeLabel(scope.type)}</small>
                  </span>
                  <button
                    aria-label={`Remove ${scope.name}`}
                    onClick={() => removeCustomScope(scope.id)}
                  ><X /></button>
                </div>
              ))}
            </div>
          </section>
        </div>
        <footer className="lifecycle-actions">
          <button
            disabled={state.isSearchRunning}
            onClick={() =>
              run({ ...config, enabled: true, runPolicy: "once" })
            }
          >
            <Play /> RUN ONCE NOW
          </button>
          <button
            className="primary"
            disabled={state.isSearchRunning}
            onClick={() =>
              run({ ...config, enabled: true, runPolicy: "recurring" })
            }
          >
            <Repeat2 /> SAVE & RUN RECURRING
          </button>
          <button
            className="save-next"
            onClick={() => {
              commit({ ...config, enabled: true, runPolicy: "recurring" });
              onClose();
            }}
          >
            SAVE FOR NEXT RUN
          </button>
        </footer>
      </aside>
    </div>
  );
}

function RegionResults({
  countryId,
  state,
}: {
  countryId: string;
  state: DashboardState;
}) {
  const config = getEffectiveCountryConfig(state, countryId);
  if (!config.enabled) return null;
  const selectedRegions = getSubnationalRegions(countryId).filter((region) =>
    config.regionIds.includes(region.id),
  );
  const visibleTargets = [
    ...selectedRegions.map((region) => ({
      id: region.id,
      name: region.name,
      type: region.type,
    })),
    ...config.customScopes.map((scope) => ({
      id: scope.id,
      name: scope.name,
      type: customScopeLabel(scope.type),
    })),
  ];
  if (!visibleTargets.length) return null;
  return (
    <div className="region-list">
      <div className="region-results-head">
        <span>ACTIVE SEARCH TARGETS</span>
        <small>{config.runPolicy === "once" ? "ONE TIME" : "RECURRING"}</small>
      </div>
      {visibleTargets.map((target) => (
        <div className="region-result-row targeted" key={target.id}>
          <i />
          <span><b>{target.name}</b><small>{target.type}</small></span>
          <strong>targeted</strong>
        </div>
      ))}
    </div>
  );
}

function customScopeLabel(type: CustomGeographicScope["type"]) {
  return customScopeTypes.find((item) => item.value === type)?.label || "Custom set";
}

function progressStatus(item?: CountrySearchProgress) {
  if (!item) return "not_started";
  if (item.phase === "completed") return item.results > 0 ? "complete" : "no_results";
  if (item.phase === "failed") return "failed";
  if (item.phase === "queued") return "queued";
  return "searching";
}

function aggregateStatus(items: CountrySearchProgress[], enabled: boolean) {
  if (!enabled) return "disabled";
  if (items.some((item) => ["searching", "reviewing", "deepening"].includes(item.phase))) return "searching";
  if (items.some((item) => item.phase === "queued")) return "queued";
  if (items.length && items.every((item) => item.phase === "failed")) return "failed";
  if (items.some((item) => item.phase === "completed" && item.results > 0)) return "complete";
  if (items.some((item) => item.phase === "completed")) return "no_results";
  return "not_started";
}
