"""Bounded HTTP transport used by qualification and crawler services.

传输层手动处理重定向，在每一跳前重新执行公网 URL 安全检查。
"""

from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional
from urllib.parse import urljoin

import httpx

from app.services.security import PublicUrlGuard


REDIRECT_STATUS_CODES = frozenset({301, 302, 303, 307, 308})
FORBIDDEN_REQUEST_HEADERS = frozenset(
    {"authorization", "proxy-authorization", "cookie"}
)


@dataclass
class ProbeResponse:
    """Transport-neutral response containing only the bounded bytes read."""

    status_code: int
    final_url: str
    headers: Mapping[str, str]
    body: bytes
    redirects: List[str]


class SafeHttpProbeClient:
    """Small, bounded public HTTP client with validated manual redirects.

    客户端不携带登录凭证，不自动跟随跳转，且严格限制读取字节数。
    """

    def __init__(
        self,
        user_agent: str,
        timeout_seconds: float,
        max_redirects: int,
        max_probe_bytes: int,
        guard: Optional[PublicUrlGuard] = None,
        client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        if not user_agent.strip():
            raise ValueError("user_agent must not be blank")
        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive")
        if max_redirects < 0:
            raise ValueError("max_redirects must be non-negative")
        if max_probe_bytes <= 0:
            raise ValueError("max_probe_bytes must be positive")
        self.user_agent = user_agent
        self.max_redirects = max_redirects
        self.max_probe_bytes = max_probe_bytes
        self.guard = guard or PublicUrlGuard()
        self.client = client or httpx.AsyncClient(
            timeout=httpx.Timeout(timeout_seconds), follow_redirects=False
        )
        self._owns_client = client is None

    async def get(
        self, url: str, headers: Optional[Dict[str, str]] = None
    ) -> ProbeResponse:
        """Follow redirects up to the configured limit via safe one-hop reads."""

        current_url = url
        redirects: List[str] = []

        for redirect_count in range(self.max_redirects + 1):
            response = await self.get_once(current_url, headers=headers)
            if response.status_code in REDIRECT_STATUS_CODES:
                location = _header(response.headers, "location")
                if not location:
                    return ProbeResponse(
                        status_code=response.status_code,
                        final_url=response.final_url,
                        headers=response.headers,
                        body=b"",
                        redirects=redirects,
                    )
                if redirect_count >= self.max_redirects:
                    raise httpx.TooManyRedirects(
                        "Source exceeded the configured redirect limit",
                        request=httpx.Request("GET", current_url),
                    )
                current_url = urljoin(response.final_url or current_url, location)
                redirects.append(current_url)
                continue
            return ProbeResponse(
                status_code=response.status_code,
                final_url=response.final_url,
                headers=response.headers,
                body=response.body,
                redirects=redirects,
            )

        raise RuntimeError("Redirect loop ended unexpectedly")

    async def get_once(
        self, url: str, headers: Optional[Dict[str, str]] = None
    ) -> ProbeResponse:
        """Fetch exactly one public HTTP hop with a hard response-size bound.

        先检查 URL，再流式读取最多 ``max_probe_bytes``，防止 SSRF 与过大响应。
        """

        request_headers = {
            "User-Agent": self.user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml,application/rss+xml,application/atom+xml,application/json;q=0.9,*/*;q=0.5",
            "Range": "bytes=0-%d" % (self.max_probe_bytes - 1),
        }
        if headers:
            forbidden = FORBIDDEN_REQUEST_HEADERS.intersection(
                str(name).casefold() for name in headers
            )
            if forbidden:
                raise ValueError("Authenticated request headers are not allowed")
            request_headers.update(headers)

        await self.guard.ensure_public(url)
        async with self.client.stream("GET", url, headers=request_headers) as response:
            body = bytearray()
            async for chunk in response.aiter_bytes():
                remaining = self.max_probe_bytes - len(body)
                if remaining <= 0:
                    break
                body.extend(chunk[:remaining])
                if len(body) >= self.max_probe_bytes:
                    break
            return ProbeResponse(
                status_code=response.status_code,
                final_url=str(response.url),
                headers=dict(response.headers),
                body=bytes(body),
                redirects=[],
            )

    async def aclose(self) -> None:
        if self._owns_client:
            await self.client.aclose()


def _header(headers: Mapping[str, str], name: str) -> Optional[str]:
    wanted = name.casefold()
    for key, value in headers.items():
        if str(key).casefold() == wanted:
            return str(value)
    return None
