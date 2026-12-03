"use client";

/**
 * Interactive SVG map. Static TopoJSON supplies geometry while dashboard selectors supply
 * status and activity; navigation callbacks are the only state changes emitted upward.
 */
import { memo, useEffect, useMemo, useRef, useState } from "react";
import { geoArea, geoGraticule10, geoNaturalEarth1, geoPath } from "d3-geo";
import { feature } from "topojson-client";
import type {
  GeometryCollection,
  Objects,
  Topology,
} from "topojson-specification";
import { Home, Minus, Plus, RotateCcw } from "lucide-react";
import { continents } from "@/lib/mockData";
import { geographicFeatureLabel, geometryCountries, geometryCountryById, geometryCountryForFeature, smallCountryIds, validateGeographicData } from "@/lib/geography";
import { type MapLevel, type SearchConfiguration } from "@/lib/dashboardState";
import type { CountrySearchProgress } from "@/lib/countrySearchAgents";

type WorldFeature = GeoJSON.Feature<GeoJSON.Geometry, { name?: string }>;
type WorldLand =
  | WorldFeature
  | GeoJSON.FeatureCollection<GeoJSON.Geometry, { name?: string }>;
interface WorldTopologyObjects extends Objects<{ name?: string }> {
  countries: GeometryCollection<{ name?: string }>;
  land: GeometryCollection<{ name?: string }>;
}
type WorldTopology = Topology<WorldTopologyObjects>;
const tone:Record<string,string>={asia:"#1595b8",europe:"#3782aa",africa:"#3a4650","north-america":"#197b96","south-america":"#536b8e",oceania:"#3e8b9b"};
const labelAnchor:Record<string,[number,number]>={asia:[650,176],europe:[492,118],africa:[500,260],"north-america":[247,150],"south-america":[336,323],oceania:[758,340]};
// Automatic bounds work poorly for trans-oceanic continent groups: remote
// islands can widen Oceania to almost the full world. Stable editorial cameras
// keep each continent legible while the fixed world outline remains behind it.
const continentCamera:Record<string,{center:[number,number];scale:number}>={
  asia:{center:[96,34],scale:240},
  europe:{center:[15,51],scale:500},
  africa:{center:[20,1],scale:290},
  "north-america":{center:[-103,42],scale:270},
  "south-america":{center:[-61,-17],scale:300},
  oceania:{center:[147,-23],scale:390},
};
const graticule=geoGraticule10();

interface Props {
  level:MapLevel;
  selectedContinentId:string|null;
  selectedCountryId:string|null;
  selectedWaveId:string;
  searchConfiguration:SearchConfiguration;
  simulationStage:number;
  isSearchRunning:boolean;
  sourceCounts?:Record<string,number>;
  countryProgress?:CountrySearchProgress[];
  onNavigateContinent:(id:string)=>void;
  onNavigateCountry:(id:string)=>void;
  onBack:()=>void;
  onGlobal:()=>void;
}

export const WorldMap=memo(function WorldMap(props:Props){
  const {level,selectedContinentId,selectedCountryId,searchConfiguration,isSearchRunning,sourceCounts={},countryProgress=[],onNavigateContinent,onNavigateCountry,onBack,onGlobal}=props;
  const [features,setFeatures]=useState<WorldFeature[]>([]);
  const [landFeature,setLandFeature]=useState<WorldLand|null>(null);
  const [hovered,setHovered]=useState<{countryId:string;continentId:string;label:string;x:number;y:number}|null>(null);
  const [zoom,setZoom]=useState(1); const [pan,setPan]=useState<[number,number]>([0,0]);
  const [fitEntered,setFitEntered]=useState(false);
  const [isDragging,setIsDragging]=useState(false);
  const drag=useRef<{x:number;y:number;px:number;py:number;moved:boolean}|null>(null);
  const suppressClick=useRef(false);
  const wrap=useRef<HTMLDivElement>(null);

  // Load geometry from the public bundle; Antarctica and sphere-sized artifacts are not interactive countries.
  useEffect(() => {
    fetch("/world-10m.json")
      .then((response) => response.json())
      .then((payload) => {
        const topology = payload as WorldTopology;
        const collection = feature(
          topology,
          topology.objects.countries,
        ) as GeoJSON.FeatureCollection<GeoJSON.Geometry, { name?: string }>;
        const interactive = collection.features.filter(
          (item) => String(item.id) !== "010",
        );
        const validPolygons = interactive.filter(
          (item) => geoArea(item) < Math.PI,
        );
        setFeatures(validPolygons);
        setLandFeature(
          feature(topology, topology.objects.land) as WorldLand,
        );
        validateGeographicData(
          interactive.map((item) => ({
            id: item.id,
            name: item.properties?.name,
          })),
        );
      });
  }, []);
  // Start the fit transition only after the map geometry exists. Previously
  // the animation completed while the TopoJSON request was still loading, so
  // continent navigation appeared to do nothing when the paths finally drew.
  useEffect(()=>{
    if(!features.length)return;
    let second=0;
    const first=requestAnimationFrame(()=>{
      second=requestAnimationFrame(()=>setFitEntered(true));
    });
    return()=>{
      cancelAnimationFrame(first);
      if(second)cancelAnimationFrame(second);
    };
  },[features.length]);

  const visibleFeatures=useMemo(()=>{
    if(level==="world")return features;
    if(level==="country")return features.filter(f=>geometryCountryForFeature(f.id,f.properties?.name)?.id===selectedCountryId);
    const selected=continents.find(c=>c.id===selectedContinentId);
    return features.filter(f=>geometryCountryForFeature(f.id,f.properties?.name)?.continent===selected?.name);
  },[features,level,selectedContinentId,selectedCountryId]);
  const selectedCountry=selectedCountryId?geometryCountryById.get(selectedCountryId):undefined;
  const isMicrostateFocus=level==="country"&&!!selectedCountryId&&smallCountryIds.has(selectedCountryId);
  // Tiny polygons need surrounding continental geometry for a stable projection fit and visible context.
  const contextualFeatures=useMemo(()=>isMicrostateFocus&&selectedCountry
    ?features.filter(f=>geometryCountryForFeature(f.id,f.properties?.name)?.continent===selectedCountry.continent)
    :visibleFeatures,[features,isMicrostateFocus,selectedCountry,visibleFeatures]);
  // The world frame never refits. Only the interactive country layer receives
  // the continent/country projection, zoom, and pan transform.
  const backgroundProjection=useMemo(()=>geoNaturalEarth1().fitExtent([[12,12],[888,416]],landFeature??{type:"FeatureCollection",features} as GeoJSON.FeatureCollection),[features,landFeature]);
  const geographyProjection=useMemo(()=>{
    if(level==="world")return geoNaturalEarth1().fitExtent([[12,12],[888,416]],landFeature??{type:"FeatureCollection",features} as GeoJSON.FeatureCollection);
    if(level==="continent"&&selectedContinentId){
      const camera=continentCamera[selectedContinentId];
      if(camera)return geoNaturalEarth1().center(camera.center).scale(camera.scale).translate([450,225]).clipExtent([[18,18],[882,418]]);
    }
    return geoNaturalEarth1().fitExtent([[62,34],[838,406]],{type:"FeatureCollection",features:contextualFeatures.length?contextualFeatures:features} as GeoJSON.FeatureCollection);
  },[features,contextualFeatures,level,landFeature,selectedContinentId]);
  const backgroundPath=useMemo(()=>geoPath(backgroundProjection),[backgroundProjection]);
  const geographyPath=useMemo(()=>geoPath(geographyProjection),[geographyProjection]);
  const featurePaths=useMemo(()=>features.map(item=>geographyPath(item)||""),[features,geographyPath]);
  const landPath=useMemo(()=>landFeature?backgroundPath(landFeature)||"":"",[landFeature,backgroundPath]);
  const graticulePath=useMemo(()=>backgroundPath(graticule)||"",[backgroundPath]);
  const focusPoint=isMicrostateFocus&&selectedCountry?geographyProjection(selectedCountry.coordinates):null;
  const focusZoom=isMicrostateFocus?3.2:1;
  const fitScale=fitEntered?1:level==="world"?.88:level==="continent"?.34:.42;
  const transform=`translate(${450+pan[0]}px, ${225+pan[1]}px) scale(${zoom*fitScale*focusZoom}) translate(-${focusPoint?.[0]??450}px, -${focusPoint?.[1]??225}px)`;
  const selectedContinent=continents.find(c=>c.id===selectedContinentId);
  const smallCountries=useMemo(()=>level==="continent"&&selectedContinent
      ?geometryCountries.filter(country=>country.continent===selectedContinent.name&&smallCountryIds.has(country.id))
      :isMicrostateFocus&&selectedCountry?[selectedCountry]:[],[level,selectedContinent,isMicrostateFocus,selectedCountry]);

  function continentFor(countryId:string){const country=geometryCountryById.get(countryId);return continents.find(c=>c.name===country?.continent);}
  function liveCountryStatus(countryId:string){
    const item=countryProgress.find(progress=>progress.countryId===countryId);
    if(!item)return "not_started";
    if(item.phase==="completed")return item.results>0?"complete":"no_results";
    if(item.phase==="failed")return "failed";
    if(item.phase==="queued")return "queued";
    return "searching";
  }
  function liveContinentStatus(continentId:string){
    const continent=continents.find(item=>item.id===continentId);
    const items=countryProgress.filter(item=>geometryCountryById.get(item.countryId)?.continent===continent?.name);
    if(!searchConfiguration.regions[continentId]?.enabled&&!items.length)return "disabled";
    if(items.some(item=>["searching","reviewing","deepening"].includes(item.phase)))return "searching";
    if(items.some(item=>item.phase==="queued"))return "queued";
    if(items.length&&items.every(item=>item.phase==="failed"))return "failed";
    if(items.some(item=>item.phase==="completed"&&item.results>0))return "complete";
    if(items.some(item=>item.phase==="completed"))return "no_results";
    return "not_started";
  }
  function continentSourceCount(continentId:string){
    const continent=continents.find(item=>item.id===continentId);
    return geometryCountries.filter(country=>country.continent===continent?.name).reduce((sum,country)=>sum+(sourceCounts[country.name]||0),0);
  }
  // Fill colors encode configuration first, then failure/completion state, then activity volume.
  function countryFill(countryId:string){
    const country=geometryCountryById.get(countryId); if(!country)return "#1c2a32"; const continent=continentFor(countryId); if(!continent)return "#1c2a32";
    if(level==="world"){if(!searchConfiguration.regions[continent.id]?.enabled&&!countryProgress.some(item=>geometryCountryById.get(item.countryId)?.continent===continent.name))return "#28323a";const alpha=continentSourceCount(continent.id)>0?.86:.56;return `${tone[continent.id]}${Math.round(alpha*255).toString(16).padStart(2,"0")}`;}
    const enabled=searchConfiguration.countries[countryId]?.enabled??searchConfiguration.regions[continent.id]?.enabled;
    if(!enabled)return "#28323a";
    if(selectedContinentId!==continent.id)return "#111b21"; const status=liveCountryStatus(countryId);if(status==="failed")return "#754238";if(status==="no_results"||status==="not_started"||status==="queued")return "#263943";return (sourceCounts[country.name]||0)>0?"#208eaa":"#22657b";
  }
  function nodeStatus(countryId:string){const continent=continentFor(countryId)!;const enabled=searchConfiguration.countries[countryId]?.enabled??searchConfiguration.regions[continent.id]?.enabled;if(level!=="world"&&!enabled)return "disabled";return level==="world"?liveContinentStatus(continent.id):liveCountryStatus(countryId);}
  function handleClick(countryId:string){if(suppressClick.current)return;const continent=continentFor(countryId);if(!continent)return;if(level==="world")onNavigateContinent(continent.id);else if(level==="continent"&&continent.id===selectedContinentId)onNavigateCountry(countryId);}
  function showTooltip(event:React.PointerEvent,countryId:string,continentId:string,label:string){const rect=wrap.current?.getBoundingClientRect();setHovered({countryId,continentId,label,x:event.clientX-(rect?.left||0)+12,y:event.clientY-(rect?.top||0)+12})}

  const tooltipCountry=hovered?geometryCountryById.get(hovered.countryId):null; const tooltipContinent=hovered?continents.find(c=>c.id===hovered.continentId):null;
  return <div className={`map-shell map-level-${level}`} ref={wrap}>
    <div className="map-grid"/><div className="map-watermark">NATURAL EARTH PROJECTION · {level.toUpperCase()} INTERACTION MODE</div>
    <svg className="world-map" viewBox="0 0 900 450" role="group" aria-label={`Interactive ${level} geographic map`}
      onWheel={e=>{e.preventDefault();setZoom(z=>Math.max(1,Math.min(3,z+(e.deltaY<0?.14:-.14))))}}
      onPointerDown={e=>{drag.current={x:e.clientX,y:e.clientY,px:pan[0],py:pan[1],moved:false}}}
      onPointerMove={e=>{if(drag.current){const dx=e.clientX-drag.current.x;const dy=e.clientY-drag.current.y;if(!drag.current.moved&&Math.hypot(dx,dy)>7){drag.current.moved=true;setIsDragging(true);e.currentTarget.setPointerCapture(e.pointerId)}if(drag.current.moved)setPan([drag.current.px+dx,drag.current.py+dy])}}}
      onPointerUp={e=>{if(drag.current?.moved){suppressClick.current=true;window.setTimeout(()=>{suppressClick.current=false},0);if(e.currentTarget.hasPointerCapture(e.pointerId))e.currentTarget.releasePointerCapture(e.pointerId)}drag.current=null;setIsDragging(false)}} onPointerCancel={()=>{drag.current=null;setIsDragging(false)}}>
      {landFeature&&<path className="map-land-outline" d={landPath}/>}<path className="map-graticule" d={graticulePath}/>
      <g className={fitEntered?"geography-layer fit-entered":"geography-layer"} style={{transform,transformOrigin:"0 0",transition:isDragging?"none":"transform .82s cubic-bezier(.16,.8,.22,1), opacity .35s ease",opacity:fitEntered?1:.55}}>
        {features.map((f,index)=>{const country=geometryCountryForFeature(f.id,f.properties?.name);if(!country)return <path key={`non-country-${index}`} d={featurePaths[index]} fill="#142129" className="map-country non-country" pointerEvents="none"/>;const continent=continentFor(country.id)!;const outside=level!=="world"&&continent.id!==selectedContinentId;const worldHover=level==="world"&&hovered?.continentId===continent.id;const selected=selectedCountryId===country.id;const status=nodeStatus(country.id);return <path key={`${country.id}-${String(f.id)}-${index}`} d={featurePaths[index]} fill={countryFill(country.id)} data-country-id={country.id} data-continent-id={continent.id} data-status={status}
          className={`map-country ${outside?"outside":""} ${worldHover?"continent-hovered":""} ${selected?"country-selected":""} status-${status}`}
          role={outside?undefined:"button"} tabIndex={outside?-1:0} aria-label={outside?undefined:level==="world"?`Open ${continent.name} via ${country.name}`:`Select ${country.name}`}
          onPointerEnter={e=>{if(!outside)showTooltip(e,country.id,continent.id,geographicFeatureLabel(f.id,country))}} onPointerLeave={()=>setHovered(null)} onClick={()=>!outside&&handleClick(country.id)} onKeyDown={e=>{if(!outside&&(e.key==="Enter"||e.key===" ")){e.preventDefault();handleClick(country.id)}}}/>})}
        {smallCountries.map(country=>{const point=geographyProjection(country.coordinates);if(!point||!Number.isFinite(point[0])||!Number.isFinite(point[1]))return null;const continent=continentFor(country.id)!;const navigate=()=>{if(!suppressClick.current)onNavigateCountry(country.id)};return <g key={`small-${country.id}`} className={`small-country-marker ${isMicrostateFocus?"selected":""}`} data-small-country-id={country.id} onPointerEnter={e=>showTooltip(e,country.id,continent.id,country.name)} onPointerLeave={()=>setHovered(null)}><circle className="small-country-hit" cx={point[0]} cy={point[1]} r="12" role="button" tabIndex={0} aria-label={`Select ${country.name}`} onClick={navigate} onKeyDown={e=>{if(e.key==="Enter"||e.key===" ")navigate()}}/><circle className="small-country-dot" cx={point[0]} cy={point[1]} r="3.5"/><text x={point[0]+6} y={point[1]-5}>{country.iso3}</text></g>})}
      </g>
      {level==="world"&&continents.map(c=>{const [x,y]=labelAnchor[c.id];const status=liveContinentStatus(c.id);const navigate=()=>{if(!suppressClick.current)onNavigateContinent(c.id)};return <g className={`continent-marker ${hovered?.continentId===c.id?"hovered":""}`} key={c.id}><circle className="continent-hit" cx={x} cy={y} r="14" role="button" tabIndex={0} aria-label={`Open ${c.name}`} onClick={navigate} onKeyDown={e=>{if(e.key==="Enter"||e.key===" ")navigate()}}/><circle cx={x} cy={y} r="4"/><text x={x+10} y={y-3}>{c.name.toUpperCase()}</text><text className="marker-sub" x={x+10} y={y+12}>{continentSourceCount(c.id)} SOURCES · {statusText(status)}</text></g>})}
    </svg>
    <div className="map-controls">
      {level!=="world"&&<button aria-label="Back one geographic level" title="Back one level" onClick={onBack}><RotateCcw/></button>}
      <button aria-label="Return to global view" title="Return to global view" onClick={onGlobal} disabled={level==="world"}><Home/></button>
      <button aria-label="Zoom in" title="Zoom in" onClick={()=>setZoom(z=>Math.min(3,z+.25))} disabled={zoom>=3}><Plus/></button>
      <button aria-label="Zoom out" title="Zoom out" onClick={()=>setZoom(z=>Math.max(1,z-.25))} disabled={zoom<=1}><Minus/></button>
      <button aria-label="Reset current geographic view" title="Fit current view" onClick={()=>{setZoom(1);setPan([0,0])}}><span>FIT</span></button>
    </div>
    <div className="map-legend"><span><i className="dot high"/>High activity</span><span><i className="dot active"/>Active</span><span><i className="dot off"/>Disabled</span><span><i className="dot fail"/>Failed</span></div>
    {isSearchRunning&&<div className="map-run-state"><i/><span>{countryProgress.filter(item=>["searching","reviewing","deepening"].includes(item.phase)).map(item=>item.countryName).slice(0,3).join(" · ")||"Preparing configured country queue"}</span></div>}
    {hovered&&tooltipCountry&&tooltipContinent&&<MapTooltip level={level} label={hovered.label} x={hovered.x} y={hovered.y} status={level==="world"?liveContinentStatus(tooltipContinent.id):liveCountryStatus(tooltipCountry.id)} sourceCount={level==="world"?continentSourceCount(tooltipContinent.id):(sourceCounts[tooltipCountry.name]||0)} geography={level==="world"?tooltipContinent.name:tooltipCountry.name}/>} 
  </div>;
});

function MapTooltip({level,label,x,y,status,sourceCount,geography}:{level:MapLevel;label:string;x:number;y:number;status:string;sourceCount:number;geography:string}){
  return <div className="map-tooltip rich" style={{left:x,top:y}}><b>{(label||geography).toUpperCase()}</b><span>{statusText(status)}</span><dl><dt>Persisted sources</dt><dd>{sourceCount}</dd><dt>View</dt><dd>{level}</dd></dl><small>{status==="no_results"?"Search completed · No sources found":status==="failed"?"Search did not complete":sourceCount?"Live API registry data":"No live search data yet"}</small></div>;
}

export function statusText(status:string){return ({not_started:"Not started",queued:"Queued",searching:"Searching",complete:"Complete",partial:"Partial",failed:"Failed",no_results:"No results",disabled:"Disabled"} as Record<string,string>)[status]||status}
