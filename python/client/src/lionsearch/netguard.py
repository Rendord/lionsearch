"""Outbound-request policy for fetching arbitrary URLs.

Only public http/https destinations are allowed. Hostnames are resolved here,
every resolved address is checked, and the connection is then pinned to a
checked address so a second DNS answer cannot redirect it (anti DNS-rebinding).
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from collections.abc import Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

from lionsearch.errors import LionSearchError

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address


def _blocked(kind_msg: str) -> LionSearchError:
    return LionSearchError("fetch_blocked", kind_msg)


def is_public_address(ip: IPAddress) -> bool:
    """True only for globally routable unicast addresses."""
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return is_public_address(ip.ipv4_mapped)
        if ip.sixtofour is not None and not is_public_address(ip.sixtofour):
            return False
        if ip.teredo is not None:
            return False
        # 64:ff9b::/96 (NAT64) embeds an IPv4 address.
        if ip in ipaddress.ip_network("64:ff9b::/96"):
            return is_public_address(ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF))
    return ip.is_global and not ip.is_multicast


@dataclass(frozen=True)
class Target:
    """A validated destination: connect to ``ip`` while presenting ``host``."""

    scheme: str
    host: str
    port: int
    ip: str


class NetGuard:
    def __init__(
        self,
        *,
        allow_private_networks: bool = False,
        allow_addresses: Iterable[str] = (),
    ) -> None:
        self._allow_all = allow_private_networks
        self._allow_addresses = {ipaddress.ip_address(a) for a in allow_addresses}

    def _address_ok(self, ip: IPAddress) -> bool:
        return self._allow_all or ip in self._allow_addresses or is_public_address(ip)

    async def check(self, url: str) -> Target:
        """Validate ``url`` and return the address to connect to."""
        try:
            parts = urlsplit(url)
            port = parts.port
        except ValueError as e:
            raise LionSearchError("invalid_args", f"not a valid URL: {url!r}") from e
        if parts.scheme not in ("http", "https"):
            raise _blocked(f"only http and https URLs are allowed (got {parts.scheme or 'none'!r})")
        host = parts.hostname
        if not host:
            raise LionSearchError("invalid_args", f"URL has no host: {url!r}")
        if parts.username or parts.password:
            raise _blocked("URLs with embedded credentials are not allowed")
        port = port or (443 if parts.scheme == "https" else 80)

        try:
            literal: IPAddress | None = ipaddress.ip_address(host)
        except ValueError:
            literal = None
        if literal is not None:
            addresses: list[IPAddress] = [literal]
        else:
            addresses = await self._resolve(host, port)

        for ip in addresses:
            if not self._address_ok(ip):
                raise _blocked(
                    f"{host} resolves to a non-public address ({ip}); "
                    "private, loopback and link-local destinations are not allowed"
                )
        return Target(parts.scheme, host, port, str(addresses[0]))

    async def _resolve(self, host: str, port: int) -> list[IPAddress]:
        loop = asyncio.get_running_loop()
        try:
            infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except socket.gaierror as e:
            raise LionSearchError("upstream_error", f"could not resolve host {host!r}") from e
        out: list[IPAddress] = []
        for info in infos:
            ip = ipaddress.ip_address(str(info[4][0]).split("%")[0])
            if ip not in out:
                out.append(ip)
        if not out:
            raise LionSearchError("upstream_error", f"could not resolve host {host!r}")
        return out
