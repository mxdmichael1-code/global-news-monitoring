"""SSRF-oriented URL policy for all direct source HTTP requests.

在网络请求前拒绝内网、本地、保留地址、异常端口与带凭证 URL。
"""

import asyncio
import ipaddress
import socket
from typing import FrozenSet
from urllib.parse import urlsplit


class UrlPolicyError(ValueError):
    """Raised when a target violates the public-web request policy."""

    pass


class PublicUrlGuard:
    """Rejects non-public targets before any source qualification request."""

    def __init__(self, allowed_ports: FrozenSet[int] = frozenset({80, 443})) -> None:
        self.allowed_ports = allowed_ports

    async def ensure_public(self, url: str) -> None:
        """Resolve every address and allow the URL only when all are global.

        检查所有 DNS 结果，可防止同一主机名同时指向公网与内网地址。
        """

        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"}:
            raise UrlPolicyError("Only public HTTP(S) URLs are supported")
        if parsed.username or parsed.password:
            raise UrlPolicyError("URLs containing credentials are not allowed")
        if not parsed.hostname:
            raise UrlPolicyError("URL has no hostname")

        try:
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
        except ValueError as exc:
            raise UrlPolicyError("URL contains an invalid port") from exc
        if port not in self.allowed_ports:
            raise UrlPolicyError("Only standard public web ports 80 and 443 are allowed")

        loop = asyncio.get_running_loop()
        try:
            addresses = await loop.getaddrinfo(
                parsed.hostname,
                port,
                type=socket.SOCK_STREAM,
                proto=socket.IPPROTO_TCP,
            )
        except socket.gaierror as exc:
            raise UrlPolicyError("Hostname could not be resolved") from exc

        if not addresses:
            raise UrlPolicyError("Hostname did not resolve to an address")
        for address in addresses:
            ip = ipaddress.ip_address(address[4][0])
            if not ip.is_global:
                raise UrlPolicyError("Private, local, reserved, or non-routable targets are blocked")
