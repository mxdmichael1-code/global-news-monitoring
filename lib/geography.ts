/**
 * Geographic normalization layer joining lean world-country coverage, richer seeded records,
 * and World Atlas feature IDs into the single CountryIntel model consumed by map components.
 */
import { worldCountries, type LeanWorldCountry as WorldCountry } from "./worldCountriesLean";
import { countries as detailedCountries, type ContinentName, type CountryIntel } from "./mockData";

const detailedByIso = new Map(detailedCountries.map((country) => [country.iso3, country]));

export function regionToContinent(country: WorldCountry): ContinentName | null {
  if (country.region === "Africa") return "Africa";
  if (country.region === "Asia") return "Asia";
  if (country.region === "Europe") return "Europe";
  if (country.region === "Oceania") return "Oceania";
  if (country.region === "Americas") return country.subregion === "South America" ? "South America" : "North America";
  return null;
}

const standardGeometryCountries: CountryIntel[] = worldCountries.flatMap((country) => {
  // Taiwan is represented as part of the China geographic node in this product model.
  if (country.cca3 === "TWN") return [];
  const continent = regionToContinent(country);
  if (!continent || !country.ccn3) return [];
  // Preserve richer seeded metrics when available; synthesize neutral coverage for all other countries.
  const detailed = detailedByIso.get(country.cca3);
  if (detailed) return [{ ...detailed, id: country.cca3.toLowerCase() }];
  const displayName=country.cca3==="HKG"?"China HK":country.cca3==="MAC"?"China Macao":country.name.common;
  return [{
    id: country.cca3.toLowerCase(),
    name: displayName,
    iso3: country.cca3,
    continent,
    sources: 0,
    events: 0,
    status: continent === "Africa" ? "disabled" : "no_results",
    mode: continent === "Africa" ? "off" : "lightweight",
    coverage: continent === "Africa" ? 0 : 100,
    updated: continent === "Africa" ? "6 days ago" : "26 min ago",
    subdivisions: "Not configured",
    subdivisionsLabel: "Subnational search is not currently configured",
    coordinates: [country.latlng[1], country.latlng[0]],
    languages: Object.values(country.languages).slice(0, 3),
  } satisfies CountryIntel];
});

const supplementalCountries: CountryIntel[] = [
  { id:"xkx",name:"Kosovo",iso3:"XKX",continent:"Europe",sources:0,events:0,status:"no_results",mode:"lightweight",coverage:100,updated:"26 min ago",subdivisions:"Not configured",subdivisionsLabel:"Subnational search is not currently configured",coordinates:[20.9,42.6],languages:["Albanian","Serbian"] },
  { id:"xnc",name:"Northern Cyprus",iso3:"XNC",continent:"Asia",sources:0,events:0,status:"not_started",mode:"lightweight",coverage:0,updated:"Never searched",subdivisions:"Not configured",subdivisionsLabel:"Subnational search is not currently configured",coordinates:[33.5,35.2],languages:["Turkish"] },
  { id:"xsl",name:"Somaliland",iso3:"XSL",continent:"Africa",sources:0,events:0,status:"disabled",mode:"off",coverage:0,updated:"6 days ago",subdivisions:"Not configured",subdivisionsLabel:"Subnational search is not currently configured",coordinates:[46,9.5],languages:["Somali","Arabic"] },
];

export const geometryCountries: CountryIntel[] = [...standardGeometryCountries, ...supplementalCountries];

export const geometryCountryByNumericId = new Map(
  worldCountries.flatMap((country) => { const match=geometryCountries.find((item)=>item.iso3===country.cca3); return country.ccn3&&match?[[country.ccn3,match] as const]:[]; }),
);

// World Atlas keeps the island geometry separate; both geometries resolve to China.
geometryCountryByNumericId.set("158", geometryCountries.find((country) => country.iso3 === "CHN")!);

export const geometryCountryById = new Map(geometryCountries.map((country) => [country.id, country]));

export const smallCountryIds = new Set(
  // Small polygons also receive point markers so they remain keyboard- and pointer-accessible.
  worldCountries.filter((country) => country.area <= 15000 && country.cca3 !== "TWN").map((country) => country.cca3.toLowerCase()),
);

export function countryMatchesQuery(country:CountryIntel, query:string){
  const normalized=query.trim().toLowerCase();
  if(!normalized)return false;
  const aliases=country.id==="chn"?" china chinese taiwan china taiwan taiwan region chinese taipei ":country.id==="hkg"?" hong kong hk china hong kong ":country.id==="mac"?" macau china macau ":"";
  return `${country.name} ${country.iso3} ${country.continent}${aliases}`.toLowerCase().includes(normalized);
}

const supplementalByGeometryName = new Map([["Kosovo","xkx"],["N. Cyprus","xnc"],["Somaliland","xsl"]]);
export function geometryCountryForFeature(id:unknown,name?:string){
  return geometryCountryByNumericId.get(String(id)) || geometryCountryById.get(supplementalByGeometryName.get(name||"")||"");
}

export function geographicFeatureLabel(id:unknown,country:CountryIntel){
  return String(id)==="158"?"China Taiwan":country.name;
}

export function validateGeographicData(geometries: {id:unknown;name?:string}[]) {
  // Development-only diagnostics expose drift between the static atlas and country metadata.
  if (process.env.NODE_ENV === "production") return;
  const duplicates = geometryCountries.filter((country, index, all) => all.findIndex((candidate) => candidate.id === country.id) !== index).map((country) => country.id);
  const geometryWithoutData = geometries.filter((item) => !geometryCountryForFeature(item.id,item.name)).map(item=>item.name||String(item.id));
  const dataWithoutGeometry = geometryCountries.filter((country) => !worldCountries.some((record) => record.cca3 === country.iso3)&&!["Kosovo","Northern Cyprus","Somaliland"].includes(country.name)).map((country) => country.iso3);
  const missingContinents = geometryCountries.filter((country) => !country.continent).map((country) => country.iso3);
  console.groupCollapsed("[Global Intelligence] Geographic data validation");
  console.info(`${geometries.length} map geometries · ${geometryCountries.length} country records`);
  if (geometryWithoutData.length) console.warn("Geometries without country data", geometryWithoutData);
  if (dataWithoutGeometry.length) console.warn("Country data without geometry", dataWithoutGeometry);
  if (duplicates.length) console.warn("Duplicate geographic IDs", duplicates);
  if (missingContinents.length) console.warn("Countries missing continent mappings", missingContinents);
  if (!geometryWithoutData.length && !dataWithoutGeometry.length && !duplicates.length && !missingContinents.length) console.info("All geographic mappings validated successfully");
  console.groupEnd();
}
