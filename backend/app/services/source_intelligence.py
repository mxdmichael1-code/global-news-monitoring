"""Conservative deterministic source profiling used before AI classification.

仅在域名或路径提供明确证据时给出基线类型和可靠度。
"""

from dataclasses import dataclass
import re
from typing import List, Optional
from urllib.parse import urlsplit


@dataclass(frozen=True)
class SourceProfile:
    """Explainable initial source type, score, and supporting reason."""

    source_type: str
    reliability_score: float
    reason: str


def infer_public_source_profile(name: str, url: str) -> SourceProfile:
    """Conservative, explainable baseline used before an AI source classifier.

    It intentionally leaves ambiguous sources as unknown rather than guessing.
    """
    domain = (urlsplit(url).hostname or "").lower()
    path = urlsplit(url).path.lower()
    label = name.lower()

    host_tokens = set(re.split(r"[.\-_]", domain))
    government_markers = (
        ".gov", ".gov.", ".go.", ".gouv.", ".gc.ca", ".bund.de",
    )
    public_institutions = {
        "europa.eu", "worldbank.org", "imf.org", "oecd.org", "bis.org",
        "federalreserve.gov", "bankofengland.co.uk", "ecb.europa.eu",
    }
    if any(marker in domain for marker in government_markers) or any(
        domain == item or domain.endswith("." + item) for item in public_institutions
    ):
        return SourceProfile("government", 0.95, "Recognized public-sector domain")
    if any(token in domain for token in (".edu", ".ac.")) or any(
        domain == item or domain.endswith("." + item)
        for item in ("arxiv.org", "ssrn.com", "nber.org")
    ):
        return SourceProfile("research", 0.85, "Recognized academic domain")

    association_tokens = {
        "association", "alliance", "federation", "chamber", "council",
    }
    if association_tokens.intersection(host_tokens) or any(
        token in label for token in association_tokens
    ):
        return SourceProfile(
            "industry_association", 0.82, "Industry membership organization signal"
        )

    media_domains = {
        "reuters.com", "apnews.com", "bloomberg.com", "ft.com", "wsj.com",
        "cnbc.com", "bbc.com", "bbc.co.uk", "economist.com", "nikkei.com",
        "caixin.com", "yicai.com", "theguardian.com", "nytimes.com",
        "washingtonpost.com", "scmp.com", "straitstimes.com", "forbes.com",
    }
    if any(domain == item or domain.endswith("." + item) for item in media_domains):
        return SourceProfile("media", 0.78, "Recognized established news publisher")

    company_paths = (
        "/investor", "/investors", "/newsroom", "/press-release",
        "/press_releases", "/corporate/news", "/media/news",
    )
    if any(token in path for token in company_paths):
        return SourceProfile("company", 0.88, "Primary company newsroom or investor path")

    media_tokens = {
        "news", "times", "journal", "gazette", "post", "press", "daily",
        "business", "finance", "financial", "markets", "media",
    }
    article_path = bool(re.search(r"/(20\d{2}/|article/|articles/|story/|stories/|news/)", path))
    if media_tokens.intersection(host_tokens) or article_path:
        return SourceProfile("media", 0.68, "News-domain or article-path signal")

    company_label_tokens = ("company", "corp", "inc", "group", "holdings", "plc", "ltd")
    if any(token in label for token in company_label_tokens):
        return SourceProfile("company", 0.78, "Corporate identity signal")
    return SourceProfile(
        "unknown",
        0.30,
        "Insufficient deterministic evidence; pending source classification",
    )


BUSINESS_TOPIC_RULES = (
    ("Policy & Regulation", ("regulation", "regulator", "policy", "law", "rule", "compliance", "antitrust", "监管", "政策", "法规")),
    ("Investment & Deals", ("investment", "funding", "acquisition", "merger", "joint venture", "ipo", "融资", "投资", "并购", "收购")),
    ("Corporate Activity", ("earnings", "revenue", "profit", "launch", "appoint", "layoff", "bankruptcy", "财报", "营收", "裁员", "破产")),
    ("Trade & Supply Chain", ("export", "import", "tariff", "sanction", "logistics", "supply chain", "trade", "出口", "进口", "关税", "供应链")),
    ("Industry & Technology", ("factory", "plant", "semiconductor", "battery", "energy", "technology", "ai ", "工厂", "半导体", "电池", "能源")),
    ("Markets & Economy", ("market", "inflation", "gdp", "interest rate", "currency", "economy", "市场", "通胀", "利率", "经济")),
)


def infer_business_topics(
    title: str, snippet: Optional[str] = None, url: str = ""
) -> List[str]:
    """Classify one discovery signal into stable, non-overlapping UI topics."""

    text = re.sub(
        r"[-_/]+",
        " ",
        " ".join((title or "", snippet or "", url or "")).casefold(),
    )
    topics = [
        topic
        for topic, keywords in BUSINESS_TOPIC_RULES
        if any(keyword.casefold() in text for keyword in keywords)
    ]
    return topics[:3] or ["General Business News"]
