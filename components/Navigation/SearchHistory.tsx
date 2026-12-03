"use client";
/**
 * Compact selector for seeded search-wave snapshots. Selection changes the dashboard's
 * derived demo metrics and feed only; it does not fetch historical backend records.
 */
import { Archive, ChevronDown } from "lucide-react";
import { historyWaves } from "@/lib/mockData";
import type { DashboardAction, DashboardState } from "@/lib/dashboardState";
export function SearchHistory({state,dispatch}:{state:DashboardState;dispatch:React.Dispatch<DashboardAction>}){return <section className="history-dock"><div className="history-head"><span><Archive/> Demo history</span><ChevronDown/></div><div className="history-list">{historyWaves.slice(0,6).map((wave,index)=><button key={wave.id} className={state.selectedWaveId===wave.id?"selected":""} onClick={()=>dispatch({type:"SELECT_WAVE",waveId:wave.id})}><span><b>{wave.label}</b><small>{index===0?`Seeded snapshot · ${wave.time}`:wave.status}</small></span><span><b>{wave.sources.toLocaleString()}</b><small>{wave.events.toLocaleString()} events</small></span></button>)}</div></section>}
