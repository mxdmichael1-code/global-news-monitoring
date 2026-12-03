/**
 * Canonical seeded dataset and shared frontend domain types. These records power the labeled
 * demo dashboard and offline fallbacks; they are examples, not live intelligence observations.
 */
export type SearchStatus =
  | "not_started"
  | "queued"
  | "complete"
  | "searching"
  | "partial"
  | "disabled"
  | "failed"
  | "no_results";

export type SearchMode = "full" | "standard" | "lightweight" | "off";

export type ContinentName =
  | "Asia"
  | "Europe"
  | "Africa"
  | "North America"
  | "South America"
  | "Oceania";

export interface Continent {
  id: string;
  name: ContinentName;
  code: string;
  sources: number;
  events: number;
  activeCountries: number;
  totalCountries: number;
  coverage: number;
  status: SearchStatus;
  mode: SearchMode;
  updated: string;
  lastSearched: string;
  activity: "high" | "medium" | "low" | "offline";
  coordinates: [number, number];
  color: string;
  trend: number;
  description: string;
}

export interface CountryIntel {
  id: string;
  name: string;
  iso3: string;
  continent: ContinentName;
  sources: number;
  events: number;
  status: SearchStatus;
  mode: SearchMode;
  coverage: number;
  updated: string;
  subdivisions: string | number;
  subdivisionsLabel: string;
  coordinates: [number, number];
  languages: string[];
}

export interface SourceMeta {
  name: string;
  type: "government" | "company" | "media" | "industry_association" | "research";
  url: string;
  language: string;
  credibility: number;
}

interface RawSourceMeta extends Omit<SourceMeta, "type"> {
  type: SourceMeta["type"] | "regulator";
}

export type EventType =
  | "Policy & Regulation"
  | "Corporate"
  | "Market"
  | "Research"
  | "Coverage";

export interface FeedHistory {
  version: string;
  timestamp: string;
  change: string;
}

interface RawFeedItem {
  id: string;
  title: string;
  summary: string;
  aiSummary: string;
  source: RawSourceMeta;
  published: string;
  detected: string;
  country: string;
  countries: string[];
  regions: string[];
  continent: ContinentName;
  industry: string;
  companies: string[];
  type: "Policy" | "Company" | "Market" | "Regulation" | "Research" | "Coverage";
  status: "NEW" | "UPDATED" | "MONITORING" | "ALERT";
  severity: "critical" | "high" | "medium" | "low";
  facts: string[];
  relatedSources: string[];
  history: FeedHistory[];
  tags: string[];
}

export interface FeedItem extends Omit<RawFeedItem, "source" | "type"> {
  source: string;
  sourceMeta: SourceMeta;
  type: EventType;
  url: string;
  language: string;
  region: string;
  company?: string;
  related: string[];
  versions: string[];
}

export interface HistoryWave {
  id: string;
  label: string;
  date: string;
  time: string;
  sources: number;
  events: number;
  countries: number;
  completion: number;
  status: "complete" | "partial" | "failed";
  duration: string;
  delta: number;
}

export interface Industry {
  id: string;
  name: string;
  events: number;
  trend: number;
  color: string;
}

export interface Company {
  id: string;
  name: string;
  country: string;
  industry: string;
  mentions: number;
  trend: number;
}

export const continents: Continent[] = [
  { id: "asia", name: "Asia", code: "AS", sources: 824, events: 317, activeCountries: 31, totalCountries: 42, coverage: 98, status: "complete", mode: "full", updated: "8 min ago", lastSearched: "01 Aug 2026, 14:00 UTC", activity: "high", coordinates: [92, 35], color: "#24c8ff", trend: 12.4, description: "Semiconductor, trade and industrial-policy activity remains elevated." },
  { id: "europe", name: "Europe", code: "EU", sources: 612, events: 246, activeCountries: 28, totalCountries: 34, coverage: 96, status: "complete", mode: "full", updated: "11 min ago", lastSearched: "01 Aug 2026, 14:00 UTC", activity: "high", coordinates: [15, 52], color: "#5ea8ff", trend: 8.7, description: "Regulatory and energy-transition signals dominate this wave." },
  { id: "africa", name: "Africa", code: "AF", sources: 126, events: 54, activeCountries: 0, totalCountries: 18, coverage: 0, status: "disabled", mode: "off", updated: "6 days ago", lastSearched: "26 Jul 2026, 02:00 UTC", activity: "offline", coordinates: [20, 4], color: "#46556a", trend: -2.1, description: "Search disabled; archived intelligence remains available." },
  { id: "north-america", name: "North America", code: "NA", sources: 388, events: 174, activeCountries: 7, totalCountries: 8, coverage: 99, status: "searching", mode: "standard", updated: "2 min ago", lastSearched: "Search in progress", activity: "high", coordinates: [-101, 43], color: "#35d6cc", trend: 15.2, description: "Live wave tracking technology, energy and monetary-policy sources." },
  { id: "south-america", name: "South America", code: "SA", sources: 174, events: 73, activeCountries: 8, totalCountries: 10, coverage: 82, status: "partial", mode: "lightweight", updated: "19 min ago", lastSearched: "01 Aug 2026, 14:00 UTC", activity: "medium", coordinates: [-60, -18], color: "#6e8dff", trend: 3.8, description: "Partial language coverage in two markets requires review." },
  { id: "oceania", name: "Oceania", code: "OC", sources: 91, events: 38, activeCountries: 5, totalCountries: 6, coverage: 88, status: "failed", mode: "standard", updated: "31 min ago", lastSearched: "01 Aug 2026, 14:00 UTC", activity: "low", coordinates: [139, -25], color: "#ff9f43", trend: -5.4, description: "One regional source cluster failed during extraction." },
];

// Helper keeps detailed seeded country records consistent with the broader CountryIntel shape.
const country = (
  id: string,
  name: string,
  iso3: string,
  continent: ContinentName,
  sources: number,
  events: number,
  status: SearchStatus,
  mode: SearchMode,
  coverage: number,
  updated: string,
  subdivisions: string | number,
  coordinates: [number, number],
  languages: string[],
): CountryIntel => ({
  id,
  name,
  iso3,
  continent,
  sources,
  events,
  status,
  mode,
  coverage,
  updated,
  subdivisions,
  subdivisionsLabel: String(subdivisions),
  coordinates,
  languages,
});

export const countries: CountryIntel[] = [
  country("cn", "China", "CHN", "Asia", 236, 71, "complete", "full", 99, "12 min ago", "18 / 31 provinces active", [104, 35], ["Chinese", "English"]),
  country("jp", "Japan", "JPN", "Asia", 148, 43, "complete", "full", 100, "9 min ago", "47 prefectures configured", [138, 37], ["Japanese", "English"]),
  country("in", "India", "IND", "Asia", 102, 39, "searching", "full", 94, "3 min ago", "21 / 28 states active", [79, 22], ["English", "Hindi"]),
  country("kr", "South Korea", "KOR", "Asia", 86, 32, "complete", "full", 98, "7 min ago", 17, [128, 36], ["Korean", "English"]),
  country("sg", "Singapore", "SGP", "Asia", 54, 27, "complete", "full", 100, "6 min ago", 5, [104, 1.3], ["English", "Chinese"]),
  country("id", "Indonesia", "IDN", "Asia", 41, 18, "partial", "standard", 83, "17 min ago", "22 / 38 provinces", [118, -2], ["Indonesian", "English"]),
  country("vn", "Vietnam", "VNM", "Asia", 36, 16, "complete", "standard", 92, "13 min ago", 63, [108, 16], ["Vietnamese", "English"]),
  country("th", "Thailand", "THA", "Asia", 31, 12, "complete", "standard", 90, "18 min ago", 77, [101, 15], ["Thai", "English"]),
  country("my", "Malaysia", "MYS", "Asia", 29, 11, "complete", "standard", 96, "14 min ago", 16, [102, 4], ["Malay", "English"]),
  country("sa", "Saudi Arabia", "SAU", "Asia", 25, 10, "complete", "standard", 91, "22 min ago", 13, [45, 24], ["Arabic", "English"]),
  country("ae", "United Arab Emirates", "ARE", "Asia", 21, 9, "complete", "standard", 95, "20 min ago", 7, [54, 24], ["Arabic", "English"]),
  country("pk", "Pakistan", "PAK", "Asia", 15, 7, "partial", "lightweight", 72, "28 min ago", "4 / 7 units", [69, 30], ["English", "Urdu"]),

  country("de", "Germany", "DEU", "Europe", 118, 46, "complete", "full", 100, "8 min ago", 16, [10, 51], ["German", "English"]),
  country("fr", "France", "FRA", "Europe", 92, 37, "complete", "full", 98, "10 min ago", 18, [2, 46], ["French", "English"]),
  country("gb", "United Kingdom", "GBR", "Europe", 89, 35, "complete", "full", 100, "7 min ago", 4, [-3, 55], ["English"]),
  country("it", "Italy", "ITA", "Europe", 58, 24, "complete", "standard", 96, "16 min ago", 20, [12, 42], ["Italian", "English"]),
  country("es", "Spain", "ESP", "Europe", 51, 21, "complete", "standard", 95, "14 min ago", 17, [-4, 40], ["Spanish", "English"]),
  country("nl", "Netherlands", "NLD", "Europe", 47, 19, "complete", "full", 100, "11 min ago", 12, [5, 52], ["Dutch", "English"]),
  country("pl", "Poland", "POL", "Europe", 42, 17, "searching", "standard", 89, "4 min ago", 16, [20, 52], ["Polish", "English"]),
  country("se", "Sweden", "SWE", "Europe", 33, 14, "complete", "standard", 98, "12 min ago", 21, [16, 62], ["Swedish", "English"]),
  country("ch", "Switzerland", "CHE", "Europe", 31, 13, "complete", "standard", 100, "15 min ago", 26, [8, 47], ["German", "French", "Italian"]),
  country("no", "Norway", "NOR", "Europe", 27, 11, "complete", "standard", 97, "19 min ago", 15, [8, 61], ["Norwegian", "English"]),
  country("ua", "Ukraine", "UKR", "Europe", 24, 12, "partial", "standard", 78, "24 min ago", "18 / 24 regions", [32, 49], ["Ukrainian", "English"]),
  country("cz", "Czechia", "CZE", "Europe", 20, 8, "complete", "lightweight", 91, "21 min ago", 14, [15, 50], ["Czech", "English"]),

  country("us", "United States", "USA", "North America", 214, 91, "searching", "full", 99, "1 min ago", "48 / 50 states active", [-100, 39], ["English", "Spanish"]),
  country("ca", "Canada", "CAN", "North America", 78, 31, "complete", "full", 100, "9 min ago", 13, [-107, 56], ["English", "French"]),
  country("mx", "Mexico", "MEX", "North America", 49, 21, "searching", "standard", 94, "3 min ago", 32, [-102, 23], ["Spanish", "English"]),
  country("cr", "Costa Rica", "CRI", "North America", 14, 7, "complete", "lightweight", 92, "17 min ago", 7, [-84, 10], ["Spanish", "English"]),
  country("pa", "Panama", "PAN", "North America", 12, 6, "complete", "lightweight", 90, "18 min ago", 10, [-80, 9], ["Spanish", "English"]),
  country("gt", "Guatemala", "GTM", "North America", 9, 4, "partial", "lightweight", 76, "26 min ago", "13 / 22 departments", [-90, 16], ["Spanish"]),
  country("do", "Dominican Republic", "DOM", "North America", 8, 4, "complete", "lightweight", 88, "22 min ago", 31, [-70, 19], ["Spanish"]),
  country("cu", "Cuba", "CUB", "North America", 4, 2, "disabled", "off", 0, "9 days ago", 15, [-79, 22], ["Spanish"]),

  country("br", "Brazil", "BRA", "South America", 68, 29, "complete", "standard", 96, "12 min ago", 27, [-52, -10], ["Portuguese", "English"]),
  country("ar", "Argentina", "ARG", "South America", 31, 14, "complete", "standard", 91, "16 min ago", 24, [-64, -34], ["Spanish", "English"]),
  country("cl", "Chile", "CHL", "South America", 24, 10, "complete", "standard", 93, "14 min ago", 16, [-71, -33], ["Spanish", "English"]),
  country("co", "Colombia", "COL", "South America", 19, 8, "partial", "lightweight", 78, "20 min ago", "20 / 32 departments", [-74, 4], ["Spanish", "English"]),
  country("pe", "Peru", "PER", "South America", 13, 5, "complete", "lightweight", 86, "23 min ago", 25, [-76, -10], ["Spanish"]),
  country("uy", "Uruguay", "URY", "South America", 7, 3, "complete", "lightweight", 90, "25 min ago", 19, [-56, -33], ["Spanish"]),
  country("ec", "Ecuador", "ECU", "South America", 6, 2, "partial", "lightweight", 67, "29 min ago", "13 / 24 provinces", [-79, -2], ["Spanish"]),
  country("py", "Paraguay", "PRY", "South America", 4, 1, "complete", "lightweight", 81, "31 min ago", 17, [-58, -23], ["Spanish", "Guarani"]),
  country("bo", "Bolivia", "BOL", "South America", 0, 0, "no_results", "lightweight", 100, "27 min ago", 9, [-65, -17], ["Spanish"]),
  country("ve", "Venezuela", "VEN", "South America", 0, 0, "failed", "lightweight", 0, "34 min ago", 23, [-66, 7], ["Spanish"]),

  country("za", "South Africa", "ZAF", "Africa", 31, 14, "disabled", "off", 0, "6 days ago", 9, [24, -29], ["English", "Afrikaans"]),
  country("ng", "Nigeria", "NGA", "Africa", 24, 10, "disabled", "off", 0, "6 days ago", 36, [8, 9], ["English"]),
  country("eg", "Egypt", "EGY", "Africa", 18, 8, "disabled", "off", 0, "6 days ago", 27, [30, 27], ["Arabic", "English"]),
  country("ke", "Kenya", "KEN", "Africa", 14, 6, "disabled", "off", 0, "6 days ago", 47, [38, 1], ["English", "Swahili"]),
  country("ma", "Morocco", "MAR", "Africa", 12, 5, "disabled", "off", 0, "6 days ago", 12, [-6, 32], ["Arabic", "French"]),
  country("gh", "Ghana", "GHA", "Africa", 9, 4, "disabled", "off", 0, "6 days ago", 16, [-2, 8], ["English"]),
  country("et", "Ethiopia", "ETH", "Africa", 7, 3, "disabled", "off", 0, "6 days ago", 12, [40, 9], ["Amharic", "English"]),
  country("tz", "Tanzania", "TZA", "Africa", 5, 2, "disabled", "off", 0, "6 days ago", 31, [35, -6], ["Swahili", "English"]),
  country("dz", "Algeria", "DZA", "Africa", 4, 1, "disabled", "off", 0, "6 days ago", 58, [2, 28], ["Arabic", "French"]),
  country("sn", "Senegal", "SEN", "Africa", 2, 1, "disabled", "off", 0, "6 days ago", 14, [-14, 14], ["French"]),

  country("au", "Australia", "AUS", "Oceania", 54, 22, "complete", "full", 98, "15 min ago", 8, [134, -25], ["English"]),
  country("nz", "New Zealand", "NZL", "Oceania", 21, 8, "complete", "standard", 100, "18 min ago", 16, [172, -41], ["English", "Maori"]),
  country("pg", "Papua New Guinea", "PNG", "Oceania", 7, 3, "failed", "lightweight", 32, "31 min ago", 22, [145, -6], ["English", "Tok Pisin"]),
  country("fj", "Fiji", "FJI", "Oceania", 4, 2, "complete", "lightweight", 84, "25 min ago", 4, [178, -18], ["English", "Fijian"]),
  country("sb", "Solomon Islands", "SLB", "Oceania", 3, 2, "partial", "lightweight", 62, "29 min ago", 9, [160, -9], ["English"]),
  country("ws", "Samoa", "WSM", "Oceania", 0, 0, "not_started", "lightweight", 0, "Never searched", 11, [-172, -14], ["Samoan", "English"]),
];

export const industries: Industry[] = [
  { id: "semiconductors", name: "Semiconductors", events: 184, trend: 18.4, color: "#24c8ff" },
  { id: "energy", name: "Energy & Climate", events: 156, trend: 7.2, color: "#35d6cc" },
  { id: "ai", name: "Artificial Intelligence", events: 149, trend: 22.8, color: "#8b7dff" },
  { id: "automotive", name: "Automotive", events: 121, trend: 4.1, color: "#5ea8ff" },
  { id: "finance", name: "Financial Services", events: 117, trend: -1.7, color: "#ffb45c" },
  { id: "pharma", name: "Pharmaceuticals", events: 96, trend: 5.9, color: "#e47cff" },
  { id: "defense", name: "Defense & Aerospace", events: 88, trend: 13.5, color: "#ff715b" },
  { id: "logistics", name: "Trade & Logistics", events: 82, trend: 2.6, color: "#64d49c" },
];

export const companies: Company[] = [
  { id: "tsmc", name: "TSMC", country: "China", industry: "Semiconductors", mentions: 84, trend: 18 },
  { id: "asml", name: "ASML", country: "Netherlands", industry: "Semiconductors", mentions: 71, trend: 12 },
  { id: "nvidia", name: "NVIDIA", country: "United States", industry: "Artificial Intelligence", mentions: 69, trend: 21 },
  { id: "samsung", name: "Samsung Electronics", country: "South Korea", industry: "Semiconductors", mentions: 63, trend: 9 },
  { id: "byd", name: "BYD", country: "China", industry: "Automotive", mentions: 58, trend: 16 },
  { id: "siemens", name: "Siemens", country: "Germany", industry: "Energy & Climate", mentions: 42, trend: 5 },
  { id: "novo", name: "Novo Nordisk", country: "Denmark", industry: "Pharmaceuticals", mentions: 39, trend: 7 },
  { id: "airbus", name: "Airbus", country: "France", industry: "Defense & Aerospace", mentions: 34, trend: 4 },
  { id: "tesla", name: "Tesla", country: "United States", industry: "Automotive", mentions: 31, trend: -3 },
  { id: "aramco", name: "Saudi Aramco", country: "Saudi Arabia", industry: "Energy & Climate", mentions: 28, trend: 2 },
];

// Raw fixtures keep source metadata nested to resemble an ingestion record.
const rawFeedItems: RawFeedItem[] = [
  {
    id: "evt-jp-chip-2026", title: "Japan publishes next-generation semiconductor investment guidelines", summary: "METI released eligibility and reporting rules for advanced fabrication support.", aiSummary: "Japan is tightening milestone-based funding controls while prioritizing domestic production of advanced logic and packaging. The policy could accelerate supplier investment in Hokkaido and Kyushu.", source: { name: "Ministry of Economy, Trade and Industry", type: "government", url: "https://www.meti.go.jp/", language: "Japanese", credibility: 98 }, published: "01 Aug 2026, 13:36 UTC", detected: "01 Aug 2026, 13:44 UTC", country: "Japan", countries: ["Japan"], regions: ["Hokkaido", "Kyushu"], continent: "Asia", industry: "Semiconductors", companies: ["Rapidus", "Sony Semiconductor"], type: "Policy", status: "NEW", severity: "high", facts: ["Support is tied to quarterly production milestones.", "Advanced packaging projects qualify from FY2027.", "Recipients must publish supply-chain resilience plans."], relatedSources: ["Nikkei Asia", "Japan External Trade Organization", "Rapidus newsroom"], history: [{ version: "v1", timestamp: "13:44 UTC", change: "Initial detection" }, { version: "v2", timestamp: "13:51 UTC", change: "English annex and two eligibility clauses added" }], tags: ["industrial policy", "chips", "subsidies"],
  },
  {
    id: "evt-eu-ai-code", title: "EU regulators open consultation on general-purpose AI code", summary: "The Commission requested evidence on transparency and systemic-risk practices.", aiSummary: "The consultation gives model providers a narrow window to shape compliance templates. Documentation, evaluation and incident-reporting expectations are likely to become the immediate operational burden.", source: { name: "European Commission", type: "regulator", url: "https://digital-strategy.ec.europa.eu/", language: "English", credibility: 99 }, published: "01 Aug 2026, 12:58 UTC", detected: "01 Aug 2026, 13:07 UTC", country: "Belgium", countries: ["Belgium", "France", "Germany"], regions: ["European Union"], continent: "Europe", industry: "Artificial Intelligence", companies: ["Mistral AI", "SAP"], type: "Regulation", status: "NEW", severity: "high", facts: ["Consultation closes 12 September 2026.", "Focus areas include model evaluation and copyright transparency.", "Systemic-risk providers receive additional reporting duties."], relatedSources: ["EU AI Office", "EUR-Lex", "Reuters"], history: [{ version: "v1", timestamp: "13:07 UTC", change: "Consultation notice detected" }], tags: ["AI Act", "compliance", "Europe"],
  },
  {
    id: "evt-us-export", title: "United States updates advanced-computing export licensing guidance", summary: "BIS clarified end-user checks for high-performance accelerator shipments.", aiSummary: "The guidance expands diligence expectations without introducing a blanket restriction. Cloud and distribution partners face greater responsibility for beneficial-owner and remote-access verification.", source: { name: "Bureau of Industry and Security", type: "government", url: "https://www.bis.gov/", language: "English", credibility: 99 }, published: "01 Aug 2026, 12:32 UTC", detected: "01 Aug 2026, 12:39 UTC", country: "United States", countries: ["United States", "China", "Singapore"], regions: ["Federal"], continent: "North America", industry: "Semiconductors", companies: ["NVIDIA", "AMD"], type: "Regulation", status: "UPDATED", severity: "critical", facts: ["Enhanced diligence applies to specified accelerator classes.", "License applicants must disclose remote-access controls.", "Guidance takes effect immediately."], relatedSources: ["Federal Register", "NVIDIA filings", "Semiconductor Industry Association"], history: [{ version: "v1", timestamp: "12:39 UTC", change: "Briefing page detected" }, { version: "v2", timestamp: "13:18 UTC", change: "Full guidance PDF indexed" }], tags: ["export controls", "accelerators", "trade"],
  },
  {
    id: "evt-cn-grid", title: "China approves new interprovincial renewable power corridors", summary: "The energy regulator approved three transmission programs linking western generation with coastal demand.", aiSummary: "The approvals support higher renewable utilization and imply near-term procurement for ultra-high-voltage equipment, storage and grid software.", source: { name: "National Energy Administration", type: "regulator", url: "https://www.nea.gov.cn/", language: "Chinese", credibility: 97 }, published: "01 Aug 2026, 11:50 UTC", detected: "01 Aug 2026, 12:04 UTC", country: "China", countries: ["China"], regions: ["Gansu", "Sichuan", "Jiangsu", "Guangdong"], continent: "Asia", industry: "Energy & Climate", companies: ["State Grid Corporation of China", "CATL"], type: "Policy", status: "NEW", severity: "medium", facts: ["Three corridors received preliminary approval.", "Combined planned capacity exceeds 24 GW.", "First construction packages are expected in Q4."], relatedSources: ["State Grid newsroom", "China Energy News"], history: [{ version: "v1", timestamp: "12:04 UTC", change: "Chinese release translated and indexed" }], tags: ["renewables", "grid", "infrastructure"],
  },
  {
    id: "evt-de-hydrogen", title: "Germany awards second wave of industrial hydrogen contracts", summary: "The economy ministry selected projects in steel, chemicals and heavy transport.", aiSummary: "The contracts reduce price risk for early industrial users. Steel and chemical clusters in the north and west are the likely first demand anchors.", source: { name: "Federal Ministry for Economic Affairs and Climate Action", type: "government", url: "https://www.bmwk.de/", language: "German", credibility: 98 }, published: "01 Aug 2026, 11:24 UTC", detected: "01 Aug 2026, 11:34 UTC", country: "Germany", countries: ["Germany", "Netherlands"], regions: ["North Rhine-Westphalia", "Lower Saxony"], continent: "Europe", industry: "Energy & Climate", companies: ["Thyssenkrupp", "BASF", "Siemens Energy"], type: "Policy", status: "MONITORING", severity: "medium", facts: ["Seven projects were selected.", "Support spans a ten-year contract window.", "Cross-border pipeline capacity is included."], relatedSources: ["Bundesnetzagentur", "Hydrogen Europe"], history: [{ version: "v1", timestamp: "11:34 UTC", change: "Award list detected" }, { version: "v2", timestamp: "12:10 UTC", change: "Company statements linked" }], tags: ["hydrogen", "contracts", "decarbonization"],
  },
  {
    id: "evt-br-battery", title: "Brazil proposes local-content credits for battery manufacturing", summary: "A draft decree introduces tax credits for cell, cathode and recycling projects.", aiSummary: "Brazil is connecting mineral policy with downstream manufacturing. The strongest beneficiaries would be integrated projects that pair local raw materials with recycling capacity.", source: { name: "Ministry of Development, Industry, Trade and Services", type: "government", url: "https://www.gov.br/mdic/", language: "Portuguese", credibility: 96 }, published: "01 Aug 2026, 10:55 UTC", detected: "01 Aug 2026, 11:13 UTC", country: "Brazil", countries: ["Brazil"], regions: ["Minas Gerais", "São Paulo"], continent: "South America", industry: "Automotive", companies: ["WEG", "BYD"], type: "Policy", status: "NEW", severity: "high", facts: ["Draft credit reaches 12% of qualifying investment.", "Recycling projects receive an additional multiplier.", "Public consultation runs for 30 days."], relatedSources: ["Brazilian Development Bank", "Valor Econômico"], history: [{ version: "v1", timestamp: "11:13 UTC", change: "Portuguese draft detected" }], tags: ["batteries", "local content", "Brazil"],
  },
  {
    id: "evt-au-critical", title: "Australia expands critical-minerals financing shortlist", summary: "Six processing and refining proposals entered detailed due diligence.", aiSummary: "The shortlist shifts policy support toward midstream processing rather than extraction. Rare-earth separation and battery-grade refining have the highest strategic relevance.", source: { name: "Department of Industry, Science and Resources", type: "government", url: "https://www.industry.gov.au/", language: "English", credibility: 98 }, published: "01 Aug 2026, 10:14 UTC", detected: "01 Aug 2026, 10:22 UTC", country: "Australia", countries: ["Australia", "Japan"], regions: ["Western Australia", "Northern Territory"], continent: "Oceania", industry: "Energy & Climate", companies: ["Iluka Resources", "Lynas Rare Earths"], type: "Policy", status: "UPDATED", severity: "medium", facts: ["Six projects advanced to due diligence.", "Financing may combine debt and guarantees.", "Final decisions are expected before year-end."], relatedSources: ["Export Finance Australia", "Australian Financial Review"], history: [{ version: "v1", timestamp: "10:22 UTC", change: "Shortlist update detected" }, { version: "v2", timestamp: "11:05 UTC", change: "Project locations reconciled" }], tags: ["critical minerals", "refining", "finance"],
  },
  {
    id: "evt-in-data", title: "India issues cross-border data-transfer implementation rules", summary: "The rules define consent records, approved safeguards and incident reporting.", aiSummary: "The framework gives multinational operators clearer transfer routes but raises audit requirements for data processors. Financial and health platforms face the most immediate implementation work.", source: { name: "Ministry of Electronics and Information Technology", type: "government", url: "https://www.meity.gov.in/", language: "English", credibility: 98 }, published: "01 Aug 2026, 09:42 UTC", detected: "01 Aug 2026, 09:49 UTC", country: "India", countries: ["India", "Singapore", "United States"], regions: ["National"], continent: "Asia", industry: "Artificial Intelligence", companies: ["Infosys", "Microsoft"], type: "Regulation", status: "NEW", severity: "high", facts: ["Transfer assessments must be retained for five years.", "High-risk breaches are reportable within 48 hours.", "A six-month transition period applies."], relatedSources: ["Digital India", "NASSCOM"], history: [{ version: "v1", timestamp: "09:49 UTC", change: "Rules indexed" }], tags: ["privacy", "data transfers", "India"],
  },
  {
    id: "evt-ca-rate", title: "Bank of Canada signals extended pause as services inflation cools", summary: "The central bank kept its policy rate unchanged and revised near-term inflation lower.", aiSummary: "The statement is mildly dovish but avoids committing to a cut. Housing costs and wage growth remain the key constraints on easing.", source: { name: "Bank of Canada", type: "regulator", url: "https://www.bankofcanada.ca/", language: "English", credibility: 99 }, published: "01 Aug 2026, 09:00 UTC", detected: "01 Aug 2026, 09:02 UTC", country: "Canada", countries: ["Canada", "United States"], regions: ["National"], continent: "North America", industry: "Financial Services", companies: ["Royal Bank of Canada", "TD Bank"], type: "Market", status: "MONITORING", severity: "medium", facts: ["Policy rate was unchanged.", "2026 inflation forecast was revised down 0.2 percentage points.", "Services inflation remains above target."], relatedSources: ["Statistics Canada", "RBC Economics", "Bloomberg"], history: [{ version: "v1", timestamp: "09:02 UTC", change: "Rate statement detected" }, { version: "v2", timestamp: "09:27 UTC", change: "Press conference transcript added" }], tags: ["rates", "inflation", "Canada"],
  },
  {
    id: "evt-za-logistics", title: "South African port modernization tender enters evaluation", summary: "Archived source monitoring indicates the Durban container-terminal tender moved to technical review.", aiSummary: "This event comes from historical data because live Africa searches are disabled. If confirmed, the tender could improve long-running capacity constraints at the country’s largest container gateway.", source: { name: "Transnet", type: "company", url: "https://www.transnet.net/", language: "English", credibility: 89 }, published: "26 Jul 2026, 08:20 UTC", detected: "26 Jul 2026, 09:02 UTC", country: "South Africa", countries: ["South Africa"], regions: ["KwaZulu-Natal"], continent: "Africa", industry: "Trade & Logistics", companies: ["Transnet"], type: "Company", status: "MONITORING", severity: "low", facts: ["Technical evaluation is underway.", "The program covers terminal equipment and operating systems.", "Live regional verification is currently disabled."], relatedSources: ["South African Government News Agency"], history: [{ version: "v1", timestamp: "26 Jul, 09:02 UTC", change: "Archived detection" }], tags: ["ports", "tender", "historical"],
  },
  {
    id: "evt-fr-drug", title: "France publishes accelerated pathway for strategic medicine capacity", summary: "Health authorities created an expedited review track for domestic production projects.", aiSummary: "The program targets supply resilience for essential medicines. Manufacturers with ready sites and validated quality systems can gain several months in authorization timing.", source: { name: "French National Agency for Medicines Safety", type: "regulator", url: "https://ansm.sante.fr/", language: "French", credibility: 98 }, published: "01 Aug 2026, 08:33 UTC", detected: "01 Aug 2026, 08:45 UTC", country: "France", countries: ["France", "Belgium"], regions: ["Île-de-France", "Auvergne-Rhône-Alpes"], continent: "Europe", industry: "Pharmaceuticals", companies: ["Sanofi", "Euroapi"], type: "Regulation", status: "NEW", severity: "medium", facts: ["Forty medicines are listed as initial priorities.", "Site-review targets are shortened to 90 days.", "Applicants must commit to EU supply thresholds."], relatedSources: ["French Health Ministry", "Les Echos"], history: [{ version: "v1", timestamp: "08:45 UTC", change: "French guidance detected" }], tags: ["pharma", "supply resilience", "France"],
  },
  {
    id: "evt-png-failure", title: "Papua New Guinea source cluster timed out during extraction", summary: "Five government and local-media endpoints failed within the configured time window.", aiSummary: "This is a coverage alert, not an intelligence event. The Oceania wave may undercount policy and mining updates until the affected sources are retried.", source: { name: "Collection Operations Monitor", type: "research", url: "local://operations/oceania", language: "English", credibility: 100 }, published: "01 Aug 2026, 13:29 UTC", detected: "01 Aug 2026, 13:29 UTC", country: "Papua New Guinea", countries: ["Papua New Guinea"], regions: ["National"], continent: "Oceania", industry: "Trade & Logistics", companies: [], type: "Coverage", status: "ALERT", severity: "high", facts: ["Five endpoints timed out.", "Estimated country coverage is 32%.", "Automatic retry is queued for 14:30 UTC."], relatedSources: ["Source registry", "Extraction log"], history: [{ version: "v1", timestamp: "13:29 UTC", change: "Failure threshold reached" }], tags: ["coverage", "failure", "retry"],
  },
];

// Flatten compatibility fields once so presentation components can use a simple stable contract.
export const feedItems: FeedItem[] = rawFeedItems.map((item) => ({
  ...item,
  type: canonicalEventType(item.type),
  source: item.source.name,
  sourceMeta: {
    ...item.source,
    type: item.source.type === "regulator" ? "government" : item.source.type,
  },
  url: item.source.url,
  language: item.source.language,
  region: item.regions[0] ?? "National",
  company: item.companies[0],
  related: item.relatedSources,
  versions: item.history.map((entry) => `${entry.version} · ${entry.timestamp} · ${entry.change}`),
}));

function canonicalEventType(type: RawFeedItem["type"]): EventType {
  if (type === "Policy" || type === "Regulation") return "Policy & Regulation";
  if (type === "Company") return "Corporate";
  return type;
}

export const historyWaves: HistoryWave[] = [
  { id: "wave-0801-1400", label: "Current wave", date: "01 Aug 2026", time: "14:00 UTC", sources: 2215, events: 902, countries: 79, completion: 94.1, status: "partial", duration: "18m 42s", delta: 11.8 },
  { id: "wave-0801-0200", label: "01 Aug · 02:00", date: "01 Aug 2026", time: "02:00 UTC", sources: 1987, events: 814, countries: 77, completion: 97.4, status: "complete", duration: "21m 08s", delta: 4.6 },
  { id: "wave-0731-1400", label: "31 Jul · 14:00", date: "31 Jul 2026", time: "14:00 UTC", sources: 1899, events: 778, countries: 76, completion: 96.8, status: "complete", duration: "20m 33s", delta: -1.2 },
  { id: "wave-0731-0200", label: "31 Jul · 02:00", date: "31 Jul 2026", time: "02:00 UTC", sources: 1922, events: 791, countries: 76, completion: 96.2, status: "complete", duration: "22m 01s", delta: 6.9 },
  { id: "wave-0730-1400", label: "30 Jul · 14:00", date: "30 Jul 2026", time: "14:00 UTC", sources: 1798, events: 731, countries: 74, completion: 91.5, status: "partial", duration: "24m 19s", delta: 3.1 },
  { id: "wave-0730-0200", label: "30 Jul · 02:00", date: "30 Jul 2026", time: "02:00 UTC", sources: 1744, events: 709, countries: 74, completion: 97.1, status: "complete", duration: "19m 52s", delta: 2.4 },
  { id: "wave-0729-1400", label: "29 Jul · 14:00", date: "29 Jul 2026", time: "14:00 UTC", sources: 1703, events: 692, countries: 73, completion: 88.4, status: "failed", duration: "27m 44s", delta: -7.3 },
];

export const globalMetrics = {
  sources: 2215,
  events: 902,
  countriesSearched: 79,
  totalCountries: countries.length,
  completion: 94.1,
  sourceFailures: 3,
  languageWarnings: 2,
  incompleteSearches: 4,
  currentWave: "01 AUG 2026 · 14:00 UTC",
} as const;

export const searchStages = [
  "Preparing search",
  "Checking registered sources",
  "Searching continents",
  "Searching countries",
  "Extracting information",
  "Grouping duplicate events",
  "Checking coverage",
  "Creating archive",
  "Complete",
] as const;
