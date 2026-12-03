"""Vendor-neutral search API contracts, adapters, and provider selection.

搜索结果在本系统中只是 discovery signal；适配器不将其升级为已核实事实。
"""

from abc import ABC, abstractmethod
import os
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse

import httpx

from app.schemas import SearchResult


def _credential_from_environment(name: str) -> Optional[str]:
    """Read one named secret from the process or the backend dotenv file.

    Pydantic reads ``.env`` into ``Settings`` but does not export arbitrary
    provider credential names to ``os.environ``. Provider secrets therefore
    need this narrow lookup instead of loading the whole dotenv file globally.
    """

    credential = os.environ.get(name)
    if credential:
        return credential
    env_path = Path(__file__).resolve().parents[2] / ".env"
    if not env_path.is_file():
        return None
    pattern = re.compile(r"^%s\s*=\s*(.*)$" % re.escape(name))
    for line in env_path.read_text(encoding="utf-8").splitlines():
        match = pattern.match(line.strip())
        if not match:
            continue
        value = match.group(1).strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        return value or None
    return None


class SearchProviderUnavailable(LookupError):
    """Raised when provider selection or required credentials are unavailable."""

    pass


class SearchProvider(ABC):
    """Pluggable discovery interface for authorized search APIs."""

    name: str

    @abstractmethod
    async def search(
        self,
        query: str,
        region: Optional[str] = None,
        industry: Optional[str] = None,
    ) -> List[SearchResult]:
        """Search one provider and return results in the shared schema."""

        raise NotImplementedError


class HttpSearchProvider(SearchProvider, ABC):
    """Base adapter for Doubao, Bing, Google, or another documented search API.

    Concrete adapters provide only request construction and response mapping.
    Credentials remain in environment configuration and are never persisted in
    the source registry.
    """

    def __init__(self, name: str, client: httpx.AsyncClient) -> None:
        self.name = name
        self.client = client

    @abstractmethod
    def build_request(
        self, query: str, region: Optional[str], industry: Optional[str]
    ) -> httpx.Request:
        raise NotImplementedError

    @abstractmethod
    def parse_response(self, response: httpx.Response) -> List[SearchResult]:
        raise NotImplementedError

    async def search(
        self,
        query: str,
        region: Optional[str] = None,
        industry: Optional[str] = None,
    ) -> List[SearchResult]:
        """Execute a vendor-built request and validate its HTTP status."""

        request = self.build_request(query, region, industry)
        response = await self.client.send(request)
        response.raise_for_status()
        return self.parse_response(response)


class InMemorySearchProvider(SearchProvider):
    """Deterministic provider for local demos and tests; it makes no network calls."""

    def __init__(self, name: str, results: Iterable[SearchResult]) -> None:
        self.name = name
        self._results = list(results)

    async def search(
        self,
        query: str,
        region: Optional[str] = None,
        industry: Optional[str] = None,
    ) -> List[SearchResult]:
        """Return deterministic copies labelled with this provider's name."""

        return [result.model_copy(update={"provider": self.name}) for result in self._results]


class ConfiguredJsonSearchProvider(SearchProvider):
    """Configuration-driven adapter for documented JSON search APIs.

    It supports provider-specific endpoints, parameter names, response paths,
    and credentials without embedding a vendor or secret in application code.
    """

    def __init__(self, config: Dict[str, Any], client: Optional[httpx.AsyncClient] = None):
        self.name = str(config["name"])
        self.endpoint = str(config["endpoint"])
        if not self.endpoint.startswith("https://"):
            raise ValueError("Configured search API endpoints must use HTTPS")
        self.query_param = str(config.get("queryParam", "q"))
        self.region_param = config.get("regionParam")
        self.industry_param = config.get("industryParam")
        self.results_path = str(config.get("resultsPath", "items"))
        self.fields = dict(config.get("fields") or {})
        self.extra_params = {
            str(key): str(value)
            for key, value in dict(config.get("extraParams") or {}).items()
        }
        self.api_key_env = config.get("apiKeyEnv")
        self.api_key_param = config.get("apiKeyParam")
        self.api_key_header = config.get("apiKeyHeader")
        self.api_key_prefix = str(config.get("apiKeyPrefix", ""))
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(15.0))
        self._owns_client = client is None

    async def search(
        self,
        query: str,
        region: Optional[str] = None,
        industry: Optional[str] = None,
    ) -> List[SearchResult]:
        """Call the configured HTTPS endpoint and map its JSON result list.

        参数名和 JSON 路径由配置提供，但凭证只在请求时从环境变量读取。
        """

        params = {**self.extra_params, self.query_param: query}
        if region and self.region_param:
            params[str(self.region_param)] = region
        if industry and self.industry_param:
            params[str(self.industry_param)] = industry
        headers = {"Accept": "application/json"}
        # 凭证边界 / Credential boundary: configuration stores only the name of
        # an environment variable.  The secret itself never enters the registry.
        if self.api_key_env:
            env_name = str(self.api_key_env)
            if not re.fullmatch(r"[A-Z][A-Z0-9_]{2,100}", env_name):
                raise ValueError("apiKeyEnv must be a valid uppercase environment name")
            credential = _credential_from_environment(env_name)
            if not credential:
                raise SearchProviderUnavailable(
                    "Credential environment variable '%s' is not set" % env_name
                )
            if self.api_key_param:
                params[str(self.api_key_param)] = credential
            elif self.api_key_header:
                headers[str(self.api_key_header)] = "%s%s" % (
                    self.api_key_prefix,
                    credential,
                )
            else:
                raise ValueError("Configured credentials need apiKeyParam or apiKeyHeader")

        response = await self.client.get(self.endpoint, params=params, headers=headers)
        response.raise_for_status()
        # Search snippets are discovery signals.  Mapping them into SearchResult
        # does not promote them to verified facts or crawler-extracted evidence.
        payload = response.json()
        raw_results = self._read_path(payload, self.results_path)
        if not isinstance(raw_results, list):
            raise ValueError("Configured resultsPath did not resolve to a list")

        results = []
        for item in raw_results:
            if not isinstance(item, dict):
                continue
            title = self._field(item, "title", "title")
            url = self._field(item, "url", "url")
            if not title or not url:
                continue
            results.append(
                SearchResult(
                    title=str(title),
                    url=str(url),
                    snippet=self._optional_field(item, "snippet", "snippet"),
                    source_name=self._optional_field(item, "sourceName", "sourceName"),
                    published_date=self._optional_field(
                        item, "publishedDate", "publishedDate"
                    ),
                    language=self._optional_field(item, "language", "language"),
                    provider=self.name,
                    retrieval_confidence=float(
                        self._field(item, "retrievalConfidence", None) or 0.5
                    ),
                )
            )
        return results

    async def aclose(self) -> None:
        if self._owns_client:
            await self.client.aclose()

    def _field(self, item: Dict[str, Any], logical_name: str, fallback: Optional[str]):
        path = self.fields.get(logical_name, fallback)
        if not path:
            return None
        return self._read_path(item, str(path))

    def _optional_field(
        self, item: Dict[str, Any], logical_name: str, fallback: Optional[str]
    ) -> Optional[str]:
        value = self._field(item, logical_name, fallback)
        return str(value) if value is not None else None

    @staticmethod
    def _read_path(payload: Any, path: str) -> Any:
        current = payload
        for part in path.split(".") if path else []:
            if not isinstance(current, dict):
                return None
            current = current.get(part)
        return current


class DoubaoResponsesSearchProvider(SearchProvider):
    """Volcano Engine Ark Responses adapter using the built-in Web Search tool.

    The model's answer is not treated as evidence. Only URL citations emitted
    by the provider become discovery signals in the shared source pipeline.
    """

    def __init__(self, config: Dict[str, Any], client: Optional[httpx.AsyncClient] = None):
        self.name = str(config["name"])
        self.endpoint = str(
            config.get("endpoint")
            or "https://ark.cn-beijing.volces.com/api/v3/responses"
        )
        if not self.endpoint.startswith("https://"):
            raise ValueError("Configured search API endpoints must use HTTPS")
        self.model = str(config.get("model") or "").strip()
        if not self.model:
            raise ValueError("Doubao Responses providers require a model")
        self.api_key_env = str(config.get("apiKeyEnv") or "VOLCENGINE_API_KEY")
        if not re.fullmatch(r"[A-Z][A-Z0-9_]{2,100}", self.api_key_env):
            raise ValueError("apiKeyEnv must be a valid uppercase environment name")
        self.maximum_results = max(1, min(20, int(config.get("maxResults", 10))))
        self.excluded_domains = {
            str(domain).strip().lower().removeprefix("www.")
            for domain in config.get("excludedDomains", [])
            if str(domain).strip()
        }
        self.retrieval_confidence = max(
            0.0, min(1.0, float(config.get("retrievalConfidence", 0.7)))
        )
        self.client = client or httpx.AsyncClient(timeout=httpx.Timeout(90.0))
        self._owns_client = client is None

    async def search(
        self,
        query: str,
        region: Optional[str] = None,
        industry: Optional[str] = None,
    ) -> List[SearchResult]:
        credential = _credential_from_environment(self.api_key_env)
        if not credential:
            raise SearchProviderUnavailable(
                "Credential environment variable '%s' is not set" % self.api_key_env
            )
        context = [query]
        if region:
            context.append("Geographic focus: %s." % region)
        if industry:
            context.append("Industry focus: %s." % industry)
        context.append(
            "Search the public web and return a list of distinct, current news articles "
            "or material events with source citations. Every cited item must match the named "
            "geography and describe a concrete business, market, investment, company, or policy "
            "event. Include the publication date when the source provides one. Use both local-language and English "
            "query variants. For a country query, prioritize publishers and official sources "
            "from that target country; do not default to the API account's locale or substitute "
            "third-country commentary when target-country reporting is available. Prefer official "
            "company newsrooms, regulators, exchanges, and "
            "established financial or business news. Exclude document-sharing libraries, "
            "generic market-report sellers, SEO aggregators, tag/search pages, undated company "
            "profiles, and duplicate syndications. Cite the specific article page, not a home page."
        )
        response = await self.client.post(
            self.endpoint,
            headers={
                "Accept": "application/json",
                "Authorization": "Bearer %s" % credential,
                "Content-Type": "application/json",
            },
            json={
                "model": self.model,
                "input": " ".join(context),
                "tools": [{"type": "web_search"}],
                "store": False,
            },
        )
        response.raise_for_status()
        payload = response.json()
        answer = self._first_output_text(payload)
        citations = [
            citation
            for citation in self._url_citations(payload)
            if self._citation_allowed(citation["url"])
        ]
        citation_count = len(citations)
        return [
            SearchResult(
                title=citation["title"] or urlparse(citation["url"]).netloc,
                url=citation["url"],
                snippet=self._citation_excerpt(answer, citation, citation_count),
                source_name=urlparse(citation["url"]).netloc,
                published_date=citation.get("published_date"),
                language=(
                    "Chinese"
                    if any(
                        "\u4e00" <= character <= "\u9fff"
                        for character in citation["title"]
                    )
                    else None
                ),
                provider=self.name,
                retrieval_confidence=self.retrieval_confidence,
            )
            for citation in citations[: self.maximum_results]
        ]

    async def aclose(self) -> None:
        if self._owns_client:
            await self.client.aclose()

    def _citation_allowed(self, url: str) -> bool:
        hostname = (urlparse(url).hostname or "").lower().removeprefix("www.")
        return not any(
            hostname == domain or hostname.endswith(".%s" % domain)
            for domain in self.excluded_domains
        )

    @staticmethod
    def _walk(value: Any):
        if isinstance(value, dict):
            yield value
            for nested in value.values():
                yield from DoubaoResponsesSearchProvider._walk(nested)
        elif isinstance(value, list):
            for nested in value:
                yield from DoubaoResponsesSearchProvider._walk(nested)

    @classmethod
    def _first_output_text(cls, payload: Any) -> Optional[str]:
        for item in cls._walk(payload):
            if item.get("type") == "output_text" and isinstance(item.get("text"), str):
                return item["text"]
        return None

    @classmethod
    def _url_citations(cls, payload: Any) -> List[Dict[str, Any]]:
        citations: List[Dict[str, Any]] = []
        seen = set()
        for item in cls._walk(payload):
            if item.get("type") != "url_citation":
                continue
            url = str(item.get("url") or "").strip()
            if not url.startswith(("https://", "http://")) or url in seen:
                continue
            seen.add(url)
            citations.append(
                {
                    "url": url,
                    "title": str(item.get("title") or "").strip(),
                    "start_index": item.get("start_index"),
                    "end_index": item.get("end_index"),
                    "published_date": item.get("published_date")
                    or item.get("publishedDate"),
                }
            )
        return citations

    @staticmethod
    def _citation_excerpt(
        answer: Optional[str], citation: Dict[str, Any], citation_count: int
    ) -> Optional[str]:
        """Return citation-local context, never a shared multi-result answer."""

        if not answer:
            return None
        start = citation.get("start_index")
        end = citation.get("end_index")
        if isinstance(start, int) and isinstance(end, int) and 0 <= start <= end:
            left = answer.rfind("\n", 0, start) + 1
            next_line = answer.find("\n", end)
            right = next_line if next_line >= 0 else len(answer)
            excerpt = " ".join(answer[left:right].split())
            return excerpt[:1200] or None
        if citation_count == 1:
            return " ".join(answer.split())[:1200] or None
        return None


def configured_search_provider(
    config: Dict[str, Any], client: Optional[httpx.AsyncClient] = None
) -> SearchProvider:
    """Build the explicitly selected provider adapter."""

    provider_type = str(config.get("type") or "json").strip().lower()
    if provider_type == "doubao_responses":
        return DoubaoResponsesSearchProvider(config, client=client)
    if provider_type == "json":
        return ConfiguredJsonSearchProvider(config, client=client)
    raise ValueError("Unsupported search provider type '%s'" % provider_type)


class SearchProviderRegistry:
    """Selects configured providers without hardcoding a vendor.

    Zero providers and ambiguous multi-provider calls fail explicitly so the
    caller cannot silently pretend a search ran successfully.
    """

    def __init__(self, providers: Optional[Iterable[SearchProvider]] = None) -> None:
        self._providers: Dict[str, SearchProvider] = {}
        for provider in providers or []:
            self.register(provider)

    def register(self, provider: SearchProvider) -> None:
        """Register or explicitly replace a provider under its stable name."""

        if not provider.name.strip():
            raise ValueError("Search providers require a non-empty name")
        self._providers[provider.name] = provider

    def names(self) -> List[str]:
        return sorted(self._providers)

    def get(self, name: Optional[str] = None) -> SearchProvider:
        """Resolve an explicit provider, or the sole provider when unambiguous.

        零个或多个未指定提供商时会明确失败，避免默默使用错误的 API。
        """

        if name:
            provider = self._providers.get(name)
            if provider is None:
                raise SearchProviderUnavailable(
                    "Search provider '%s' is not configured" % name
                )
            return provider
        if len(self._providers) == 1:
            return next(iter(self._providers.values()))
        if not self._providers:
            raise SearchProviderUnavailable(
                "No search provider is configured. Register a documented search API adapter "
                "or ingest provider results through /discovery/ingest."
            )
        raise SearchProviderUnavailable(
            "Multiple search providers are configured; select one by name"
        )

    async def aclose(self) -> None:
        for provider in self._providers.values():
            close = getattr(provider, "aclose", None)
            if close:
                await close()
