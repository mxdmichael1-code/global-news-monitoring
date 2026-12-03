/**
 * Pure dashboard state model, reducer, selectors, and deterministic demo-metric derivations.
 * This module owns no browser storage or network calls; callers provide persistence and effects.
 */
import { continents, feedItems, historyWaves, searchStages, type FeedItem, type SearchMode, type SearchStatus } from "./mockData";
import { geometryCountries, geometryCountryById } from "./geography";

export type MapLevel = "world" | "continent" | "country";
export type FeedTab = "sources" | "events" | "policies" | "companies" | "coverage";

export interface DashboardFilters {
  continentId: string;
  countryId: string;
  industry: string;
  updateType: string;
  sourceType: string;
  language: string;
  recordState: string;
  publicationRange: string;
  detectionRange: string;
}

export interface RegionConfiguration { enabled: boolean; mode: SearchMode; frequency: string; languages: string[]; provinceSearch: boolean; }
export interface CustomGeographicScope { id:string; name:string; type:"auditor_offices"|"customs_offices"|"regulatory_district"|"historical_region"|"custom"; }
export interface CountrySearchConfiguration { enabled:boolean; mode:SearchMode; frequency:string; scope:"national"|"regions"; regionIds:string[]; customScopes:CustomGeographicScope[]; runPolicy:"once"|"recurring"; inDefaultMapping:boolean; }
export interface SearchConfiguration { regions: Record<string, RegionConfiguration>; countries:Record<string,CountrySearchConfiguration>; topicPriorities: string[]; searchBrief:string; }

export const DASHBOARD_PREFERENCES_KEY = "global-intelligence-dashboard-preferences-v2";

export interface ContinentConfigurationSummary {
  status:"standardized"|"customized"|"off";
  enabled:boolean;
  mode:SearchMode;
  frequency:string;
  exceptionCount:number;
}

export interface DashboardState {
  mapLevel: MapLevel;
  selectedContinentId: string | null;
  selectedCountryId: string | null;
  selectedWaveId: string;
  selectedSourceId: string | null;
  activeFeedTab: FeedTab;
  filters: DashboardFilters;
  searchConfiguration: SearchConfiguration;
  isSearchRunning: boolean;
  searchStage: number;
  lastSearchCompletedAt: string;
  query: string;
  timeRange: string;
  frequency: string;
  filterOpen: boolean;
  configOpen: boolean;
}

const emptyFilters: DashboardFilters = { continentId:"all",countryId:"all",industry:"all",updateType:"all",sourceType:"all",language:"all",recordState:"all",publicationRange:"24h",detectionRange:"24h" };
export const initialDashboardState: DashboardState = {
  mapLevel:"world", selectedContinentId:null, selectedCountryId:null, selectedWaveId:"live", selectedSourceId:null, activeFeedTab:"sources", filters:emptyFilters,
  // A fresh browser starts with every geography off; countries are added explicitly.
  searchConfiguration:{ regions:Object.fromEntries(continents.map((c)=>[c.id,{enabled:false,mode:"off" as SearchMode,frequency:"Every 12 hours",languages:["Local language","English"],provinceSearch:false}])), countries:{}, topicPriorities:["Semiconductors","Energy","Regulation"], searchBrief:"" },
  isSearchRunning:false,searchStage:0,lastSearchCompletedAt:"No live search completed",query:"",timeRange:"Current wave",frequency:"Every 12 hours",filterOpen:false,configOpen:false,
};

export type DashboardAction =
  | {type:"NAVIGATE_WORLD"}
  | {type:"NAVIGATE_CONTINENT";continentId:string}
  | {type:"NAVIGATE_COUNTRY";countryId:string}
  | {type:"BACK"}
  | {type:"SELECT_WAVE";waveId:string}
  | {type:"SELECT_SOURCE";sourceId:string|null}
  | {type:"SET_TAB";tab:FeedTab}
  | {type:"SET_QUERY";query:string}
  | {type:"SET_TIME_RANGE";value:string}
  | {type:"SET_FREQUENCY";value:string}
  | {type:"SET_FILTERS";filters:DashboardFilters}
  | {type:"TOGGLE_FILTER";open?:boolean}
  | {type:"TOGGLE_CONFIG";open?:boolean}
  | {type:"SET_REGION_CONFIG";regionId:string;config:RegionConfiguration}
  | {type:"SET_COUNTRY_CONFIG";countryId:string;config:CountrySearchConfiguration}
  | {type:"CLEAR_COUNTRY_CONFIG";countryId:string}
  | {type:"SET_CONTINENT_MAPPING";continentId:string;enabled:boolean}
  | {type:"CLEAR_DEFAULT_MAPPING"}
  | {type:"SET_TOPIC_PRIORITIES";topics:string[]}
  | {type:"HYDRATE_PREFERENCES";preferences:Partial<Pick<DashboardState,"filters"|"searchConfiguration"|"timeRange"|"frequency">>}
  | {type:"START_SEARCH"}
  | {type:"ADVANCE_SEARCH"}
  | {type:"FINISH_SEARCH";completedAt?:string;countryId?:string}
  | {type:"FAIL_SEARCH"};

// State transitions remain immutable so memoized selectors and React rendering see each change.
export function dashboardReducer(state:DashboardState, action:DashboardAction):DashboardState {
  switch(action.type){
    case "NAVIGATE_WORLD": return {...state,mapLevel:"world",selectedContinentId:null,selectedCountryId:null};
    case "NAVIGATE_CONTINENT": return {...state,mapLevel:"continent",selectedContinentId:action.continentId,selectedCountryId:null};
    case "NAVIGATE_COUNTRY": { const country=geometryCountryById.get(action.countryId); return country?{...state,mapLevel:"country",selectedContinentId:continents.find(c=>c.name===country.continent)?.id||null,selectedCountryId:action.countryId}:state; }
    case "BACK": return state.mapLevel==="country"&&state.selectedContinentId?{...state,mapLevel:"continent",selectedCountryId:null}:state.mapLevel==="continent"?{...state,mapLevel:"world",selectedContinentId:null,selectedCountryId:null}:state;
    case "SELECT_WAVE": return {...state,selectedWaveId:action.waveId};
    case "SELECT_SOURCE": return {...state,selectedSourceId:action.sourceId};
    case "SET_TAB": return {...state,activeFeedTab:action.tab};
    case "SET_QUERY": return {...state,query:action.query};
    case "SET_TIME_RANGE": return {...state,timeRange:action.value};
    case "SET_FREQUENCY": return {...state,frequency:action.value};
    case "SET_FILTERS": return {...state,filters:action.filters,filterOpen:false};
    case "TOGGLE_FILTER": return {...state,filterOpen:action.open??!state.filterOpen};
    case "TOGGLE_CONFIG": return {...state,configOpen:action.open??!state.configOpen};
    case "SET_REGION_CONFIG": {
      // A continent edit is an explicit bulk standardization: every member
      // returns to the same inherited profile. Default-mapping membership is
      // independent, so mapped countries remain selected without exceptions.
      const continent=continents.find(item=>item.id===action.regionId);
      const memberIds=new Set(geometryCountries.filter(item=>item.continent===continent?.name).map(item=>item.id));
      const countries=Object.fromEntries(Object.entries(state.searchConfiguration.countries).flatMap(([id,config])=>{
        if(!memberIds.has(id))return [[id,config]];
        if(!config.inDefaultMapping)return [];
        return [[id,{enabled:action.config.enabled,mode:action.config.mode,frequency:action.config.frequency,scope:"national" as const,regionIds:["national"],customScopes:[],runPolicy:"recurring" as const,inDefaultMapping:true}]];
      }));
      return {...state,searchConfiguration:{...state.searchConfiguration,regions:{...state.searchConfiguration.regions,[action.regionId]:action.config},countries}};
    }
    case "SET_COUNTRY_CONFIG": {
      const country=geometryCountryById.get(action.countryId);if(!country)return state;
      const continent=continents.find(item=>item.name===country.continent);if(!continent)return state;
      const regions={...state.searchConfiguration.regions};
      const countries={...state.searchConfiguration.countries};
      const nextConfig=normalizeCountryConfig(action.config);
      const inherited=getInheritedCountryConfig({...state,searchConfiguration:{...state.searchConfiguration,regions,countries}},action.countryId);
      if(countryPoliciesEqual(nextConfig,inherited)&&!nextConfig.inDefaultMapping)delete countries[action.countryId];else countries[action.countryId]=nextConfig;
      let nextState={...state,searchConfiguration:{...state.searchConfiguration,regions,countries}};
      const summary=getContinentConfigurationSummary(nextState,continent.id);
      if(summary.status!=="customized"){
        regions[continent.id]={...regions[continent.id],enabled:summary.enabled,mode:summary.mode,frequency:summary.frequency};
        const memberIds=new Set(geometryCountries.filter(item=>item.continent===continent.name).map(item=>item.id));
        for(const id of memberIds)delete countries[id];
        nextState={...nextState,searchConfiguration:{...nextState.searchConfiguration,regions,countries}};
      }
      return nextState;
    }
    case "CLEAR_COUNTRY_CONFIG": {
      const countries={...state.searchConfiguration.countries};delete countries[action.countryId];
      return {...state,searchConfiguration:{...state.searchConfiguration,countries}};
    }
    case "SET_CONTINENT_MAPPING": {
      const continent=continents.find(item=>item.id===action.continentId);if(!continent)return state;
      const memberIds=geometryCountries.filter(item=>item.continent===continent.name).map(item=>item.id);
      const region=state.searchConfiguration.regions[action.continentId];
      const nextMode:SearchMode=action.enabled?(region.mode==="off"?"standard":region.mode):"off";
      const regions={...state.searchConfiguration.regions,[action.continentId]:{
        ...region,
        enabled:action.enabled,
        mode:nextMode,
      }};
      const countries={...state.searchConfiguration.countries};
      for(const countryId of memberIds){
        if(!action.enabled){delete countries[countryId];continue;}
        const current=getEffectiveCountryConfig(state,countryId);
        countries[countryId]={
          ...current,
          enabled:true,
          mode:current.mode==="off"?"standard":current.mode,
          inDefaultMapping:true,
        };
      }
      return {...state,searchConfiguration:{...state.searchConfiguration,regions,countries}};
    }
    case "CLEAR_DEFAULT_MAPPING": return {...state,searchConfiguration:{
      ...state.searchConfiguration,
      regions:Object.fromEntries(continents.map(item=>[item.id,{
        ...state.searchConfiguration.regions[item.id],enabled:false,mode:"off" as SearchMode,
      }])),
      countries:{},
    }};
    case "SET_TOPIC_PRIORITIES": return {...state,searchConfiguration:{...state.searchConfiguration,topicPriorities:action.topics}};
    case "HYDRATE_PREFERENCES": return {...state,...action.preferences};
    case "START_SEARCH": return {...state,isSearchRunning:true,searchStage:0,selectedWaveId:"live"};
    case "ADVANCE_SEARCH": return {...state,searchStage:Math.min(searchStages.length-2,state.searchStage+1)};
    // One-time country scopes deactivate only after a successful run; recurring scopes remain enabled.
    case "FINISH_SEARCH": return {...state,isSearchRunning:false,searchStage:0,lastSearchCompletedAt:action.completedAt??state.lastSearchCompletedAt,searchConfiguration:{...state.searchConfiguration,countries:Object.fromEntries(Object.entries(state.searchConfiguration.countries).map(([id,config])=>[id,config.runPolicy==="once"&&(!action.countryId||id===action.countryId)?{...config,enabled:false}:config]))}};
    case "FAIL_SEARCH": return {...state,isSearchRunning:false,searchStage:0};
  }
}

export function getEffectiveCountryConfig(state:DashboardState,countryId:string):CountrySearchConfiguration{
  const override=state.searchConfiguration.countries[countryId];if(override)return normalizeCountryConfig(override);
  // Materialize inherited settings into a complete value so editors need no special inheritance branch.
  return getInheritedCountryConfig(state,countryId);
}

export function getInheritedCountryConfig(state:DashboardState,countryId:string):CountrySearchConfiguration{
  const country=geometryCountryById.get(countryId)!;const continent=continents.find(c=>c.name===country.continent)!;const inherited=state.searchConfiguration.regions[continent.id];
  return {enabled:inherited.enabled,mode:inherited.mode,frequency:inherited.frequency,scope:"national",regionIds:["national"],customScopes:[],runPolicy:"recurring",inDefaultMapping:false};
}

export function getContinentConfigurationSummary(state:DashboardState,continentId:string):ContinentConfigurationSummary{
  const continent=continents.find(item=>item.id===continentId)!;
  const members=geometryCountries.filter(item=>item.continent===continent.name);
  const policies=members.map(item=>getEffectiveCountryConfig(state,item.id));
  const first=policies[0]??getInheritedCountryConfig(state,members[0]?.id);
  const allSame=policies.length>0&&policies.every(policy=>countryPoliciesEqual(policy,first));
  const representable=allSame&&first.scope==="national"&&first.regionIds.length===1&&first.regionIds[0]==="national"&&first.customScopes.length===0&&first.runPolicy==="recurring";
  const enabled=policies.some(policy=>policy.enabled);
  const exceptionCount=members.filter(item=>{
    const override=state.searchConfiguration.countries[item.id];
    return Boolean(override)&&!countryPoliciesEqual(override,getInheritedCountryConfig(state,item.id));
  }).length;
  return {status:representable?(enabled?"standardized":"off"):"customized",enabled,mode:representable?first.mode:state.searchConfiguration.regions[continentId].mode,frequency:representable?first.frequency:state.searchConfiguration.regions[continentId].frequency,exceptionCount};
}

export function hasCountryPolicyException(state:DashboardState,countryId:string){
  const override=state.searchConfiguration.countries[countryId];
  return Boolean(override)&&!countryPoliciesEqual(override!,getInheritedCountryConfig(state,countryId));
}

function normalizeCountryConfig(config:CountrySearchConfiguration):CountrySearchConfiguration{
  return {...config,inDefaultMapping:Boolean(config.inDefaultMapping),regionIds:Array.isArray(config.regionIds)&&config.regionIds.length?[...config.regionIds]:["national"],customScopes:Array.isArray(config.customScopes)?config.customScopes.filter(scope=>scope&&typeof scope.name==="string").map(scope=>({...scope})):[]};
}

function countryPoliciesEqual(left:CountrySearchConfiguration,right:CountrySearchConfiguration){
  const a=normalizeCountryConfig(left);const b=normalizeCountryConfig(right);
  return a.enabled===b.enabled&&a.mode===b.mode&&a.frequency===b.frequency&&a.scope===b.scope&&a.runPolicy===b.runPolicy&&a.regionIds.join("|")===b.regionIds.join("|")&&a.customScopes.map(scope=>`${scope.type}:${scope.name}`).join("|")===b.customScopes.map(scope=>`${scope.type}:${scope.name}`).join("|");
}

function hash(value:string){ return [...value].reduce((sum,char)=>sum+char.charCodeAt(0),0); }
function waveIndex(waveId:string){ return Math.max(0,historyWaves.findIndex(w=>w.id===waveId)); }
// Stable ID-based variation makes archived demo snapshots change without randomizing between renders.
function waveFactor(waveId:string,nodeId:string){ const index=waveIndex(waveId); return index===0?1:Math.max(.58,.94-index*.055+((hash(nodeId)%9)-4)/100); }

export interface NodeMetrics { sources:number;events:number;completion:number;status:SearchStatus;updated:string; }
export function getCountryMetrics(countryId:string,waveId:string):NodeMetrics {
  const country=geometryCountryById.get(countryId)!; const index=waveIndex(waveId); const factor=waveFactor(waveId,countryId);
  let status=country.status; if(index>0&&status!=="disabled"){ const marker=(hash(countryId)+index)%17; status=marker===0?"failed":marker<3?"partial":country.sources===0?"no_results":"complete"; }
  return {sources:Math.round(country.sources*factor),events:Math.round(country.events*factor*.94),completion:status==="failed"?42:status==="partial"?78:status==="disabled"||status==="not_started"?0:100,status,updated:index===0?country.updated:`${index*12+3}h before snapshot`};
}
export function getContinentMetrics(continentId:string,waveId:string):NodeMetrics & {configured:number;searched:number;withResults:number} {
  const base=continents.find(c=>c.id===continentId)!; const factor=waveFactor(waveId,continentId); const members=geometryCountries.filter(c=>c.continent===base.name); const metrics=members.map(c=>getCountryMetrics(c.id,waveId));
  const configured=base.totalCountries; const searched=Math.min(configured,metrics.filter(m=>!["not_started","queued","disabled"].includes(m.status)).length); const withResults=Math.min(base.activeCountries,metrics.filter(m=>m.sources>0).length);
  return {sources:Math.round(base.sources*factor),events:Math.round(base.events*factor*.95),completion:base.status==="disabled"?0:Math.max(64,Math.round(base.coverage-(waveIndex(waveId)*2)+((hash(continentId)%5)-2))),status:base.status,updated:waveIndex(waveId)===0?base.updated:`${waveIndex(waveId)*12+4}h before snapshot`,configured,searched,withResults};
}
export function getGlobalMetrics(waveId:string){ const nodes=continents.map(c=>getContinentMetrics(c.id,waveId)); return {sources:nodes.reduce((s,n)=>s+n.sources,0),events:nodes.reduce((s,n)=>s+n.events,0),completion:Math.round(nodes.filter(n=>n.status!=="disabled").reduce((s,n)=>s+n.completion,0)/5),searched:nodes.reduce((s,n)=>s+n.searched,0)}; }

export function selectFeed(state:DashboardState):FeedItem[]{
  // Apply geographic context first, explicit filter controls second, and time windows last.
  const index=waveIndex(state.selectedWaveId); let items=index===0?feedItems:feedItems.filter((_,i)=>(i+index)%3!==0);
  const continent=continents.find(c=>c.id===state.selectedContinentId); const country=geometryCountryById.get(state.selectedCountryId||"");
  if(country) items=items.filter(item=>item.country===country.name||item.countries.includes(country.name)); else if(continent) items=items.filter(item=>item.continent===continent.name);
  const f=state.filters; if(f.continentId!=="all"){const c=continents.find(x=>x.id===f.continentId);items=items.filter(i=>i.continent===c?.name)} if(f.countryId!=="all"){const c=geometryCountryById.get(f.countryId);items=items.filter(i=>i.countries.includes(c?.name||""))} if(f.industry!=="all")items=items.filter(i=>i.industry===f.industry); if(f.updateType!=="all")items=items.filter(i=>i.type===f.updateType); if(f.sourceType!=="all")items=items.filter(i=>i.sourceMeta.type===f.sourceType); if(f.language!=="all")items=items.filter(i=>i.language===f.language); if(f.recordState!=="all")items=items.filter(i=>i.status===f.recordState);
  items=filterByRange(items,"published",f.publicationRange);items=filterByRange(items,"detected",f.detectionRange);
  const topRange:Record<string,string>={"Last 12 hours":"12h","Last 24 hours":"24h","Last 7 days":"7d"};if(topRange[state.timeRange])items=filterByRange(items,"detected",topRange[state.timeRange]);
  return items;
}

function filterByRange(items:FeedItem[],field:"published"|"detected",range:string){
  const hours={"12h":12,"24h":24,"7d":168}[range];if(!hours||!items.length)return items;
  // Seeded dates are historical, so ranges are relative to the newest record rather than today's clock.
  const timestamps=items.map(item=>Date.parse(item[field])).filter(Number.isFinite);if(!timestamps.length)return items;
  const newest=Math.max(...timestamps);const cutoff=newest-hours*60*60*1000;return items.filter(item=>{const value=Date.parse(item[field]);return !Number.isFinite(value)||value>=cutoff});
}
