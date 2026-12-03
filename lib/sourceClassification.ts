export type ClassifiableSource = {
  sourceType: string;
  domain: string;
  url: string;
  name: string;
  industryFocus: string[];
};

/** UI fallback for older persisted rows created before automatic classification. */
export function displaySourceType(source: ClassifiableSource) {
  if (source.sourceType && source.sourceType !== "unknown") return source.sourceType;
  const domain = source.domain.toLowerCase().replace(/^www\./, "");
  const path = safePath(source.url);
  if (/(^|\.)(gov|go|gouv)(\.|$)/.test(domain) || domain.endsWith("europa.eu") || domain.endsWith("bund.de")) return "government";
  if (/\.(edu|ac)\./.test(`.${domain}.`) || ["arxiv.org", "ssrn.com", "nber.org"].some((item) => domain.endsWith(item))) return "research";
  if (/(association|alliance|federation|chamber|council)/.test(`${domain} ${source.name.toLowerCase()}`)) return "industry_association";
  if (/(\/investors?|\/newsroom|\/press-release|\/corporate\/news|\/media\/news)/.test(path)) return "company";
  if (/(reuters|apnews|bloomberg|financialtimes|ft\.com|wsj|cnbc|bbc|economist|nikkei|caixin|yicai|guardian|nytimes|washingtonpost|scmp|straitstimes|forbes)/.test(domain)) return "media";
  if (/(news|times|journal|gazette|post|press|daily|business|finance|financial|markets|media)/.test(domain) || /\/(20\d{2}\/|article|story|news)\//.test(path)) return "media";
  return "unclassified";
}

export function displaySourceTopics(source: ClassifiableSource) {
  const topics = source.industryFocus.filter((item) => item && item !== "General");
  return topics.length ? topics.join(" · ") : "General Business News";
}

function safePath(url: string) {
  try {
    return new URL(url).pathname.toLowerCase();
  } catch {
    return "";
  }
}
