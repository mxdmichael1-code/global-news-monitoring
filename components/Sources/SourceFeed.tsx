"use client";
/**
 * Paginated, sortable presentation of the feed selected by dashboard state. Tab projections
 * and sorting are local UI operations; opening a row only selects its source-detail record.
 */
import { useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Filter, Inbox } from "lucide-react";
import type { FeedItem } from "@/lib/mockData";
import type { DashboardAction, DashboardState, FeedTab } from "@/lib/dashboardState";
import { continents, historyWaves } from "@/lib/mockData";
import { geometryCountryById } from "@/lib/geography";

const tabs:{id:FeedTab;label:string}[]=[{id:"sources",label:"Latest Sources"},{id:"events",label:"Unique Events"},{id:"policies",label:"Policies"},{id:"companies",label:"Companies"},{id:"coverage",label:"Coverage"}];
const PAGE_SIZE=5;
export function SourceFeed({state,dispatch,items}:{state:DashboardState;dispatch:React.Dispatch<DashboardAction>;items:FeedItem[]}){
  const [page,setPage]=useState(0);const [sort,setSort]=useState("detected");
  const tabCounts=useMemo(()=>Object.fromEntries(tabs.map(tab=>[tab.id,itemsForTab(items,tab.id).length])) as Record<FeedTab,number>,[items]);
  const visibleItems=useMemo(()=>itemsForTab(items,state.activeFeedTab),[items,state.activeFeedTab]);
  // Clone before sorting so the shared seeded array and selector output retain their source order.
  const sorted=useMemo(()=>[...visibleItems].sort((a,b)=>sort==="severity"?severity(b)-severity(a):sort==="publisher"?a.source.localeCompare(b.source):Date.parse(b.detected)-Date.parse(a.detected)),[visibleItems,sort]);const pages=Math.max(1,Math.ceil(sorted.length/PAGE_SIZE));const rows=sorted.slice(page*PAGE_SIZE,(page+1)*PAGE_SIZE);
  const continent=continents.find(c=>c.id===state.selectedContinentId);const country=geometryCountryById.get(state.selectedCountryId||"");const waveLabel=state.selectedWaveId===historyWaves[0].id?"Current wave":"Historical snapshot";
  return <section className="feed-panel panel" aria-label="Seeded demo intelligence feed"><div className="feed-tabs">{tabs.map(tab=><button key={tab.id} onClick={()=>dispatch({type:"SET_TAB",tab:tab.id})} aria-pressed={state.activeFeedTab===tab.id} className={state.activeFeedTab===tab.id?"active":""}>{tab.label}<small>{tabCounts[tab.id]}</small></button>)}<div className="feed-actions"><span>DEMO · {country?.name||continent?.name||"Global"} · {waveLabel} · {tabs.find(t=>t.id===state.activeFeedTab)?.label}</span><select aria-label="Sort feed" value={sort} onChange={e=>setSort(e.target.value)}><option value="detected">Newest detected</option><option value="severity">Highest priority</option><option value="publisher">Publisher A–Z</option></select><button onClick={()=>dispatch({type:"TOGGLE_FILTER",open:true})}><Filter/> FILTER</button></div></div>
    <div className="feed-header"><span>INTELLIGENCE SIGNAL</span><span>SOURCE</span><span>GEOGRAPHY</span><span>CLASSIFICATION</span><span>DETECTED</span><span>STATUS</span></div>
    <div className="feed-scroll">{rows.length?rows.map(item=>{const geography=geographyContext(item,country?.name);return <button className="feed-row" key={item.id} onClick={()=>dispatch({type:"SELECT_SOURCE",sourceId:item.id})}><span className="signal-cell"><i className={`severity ${item.severity}`}/><span><b>{item.title}</b><small>{item.summary}</small></span></span><span><b>{item.source}</b><small>{item.sourceMeta.type} · {item.language}</small></span><span><b>{geography.primary}</b><small>{geography.detail}</small></span><span><b>{item.industry}</b><small>{item.type}</small></span><span><b>{item.detected}</b><small>Published {item.published}</small></span><span><em className={`feed-status ${item.status.toLowerCase()}`}>{item.status}</em><ChevronRight/></span></button>}):<div className="feed-empty"><Inbox/><b>No records match this view</b><span>Change the geography, wave, feed tab, or active filters.</span></div>}</div>
    <footer className="feed-pagination"><span>{sorted.length?`${page*PAGE_SIZE+1}–${Math.min((page+1)*PAGE_SIZE,sorted.length)} of ${sorted.length}`:"0 records"}</span><button disabled={page===0} onClick={()=>setPage(p=>p-1)}><ChevronLeft/> PREVIOUS</button><small>PAGE {page+1} / {pages}</small><button disabled={page>=pages-1} onClick={()=>setPage(p=>p+1)}>NEXT <ChevronRight/></button></footer>
  </section>;
}
function severity(item:FeedItem){return {critical:4,high:3,medium:2,low:1}[item.severity]}
function geographyContext(item:FeedItem,selectedCountry?:string){
  // Multi-country signals foreground the selected affected market while preserving the primary origin.
  if(selectedCountry&&item.country!==selectedCountry&&item.countries.includes(selectedCountry)){
    return {primary:selectedCountry,detail:`Affected market · Primary: ${item.country}`};
  }
  return {primary:item.country,detail:item.region};
}
function itemsForTab(items:FeedItem[],tab:FeedTab){if(tab==="events")return items.filter(item=>item.type!=="Coverage");if(tab==="policies")return items.filter(item=>item.type==="Policy & Regulation");if(tab==="companies")return items.filter(item=>item.type==="Corporate"||item.companies.length>0);if(tab==="coverage")return items.filter(item=>item.type==="Coverage");return items}
