"""Fetch a URL and reduce it to plain text, with SSRF protections."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import urljoin, urlsplit

import httpx

from lionsearch.errors import LionSearchError
from lionsearch.netguard import NetGuard
from lionsearch.text import html_to_text
from lionsearch.v1 import lionsearch_pb2 as pb

MAX_REDIRECTS = 5
_TRIM = re.compile(r"^[ \t\n\f\v\r]+|[ \t\n\f\v\r]+$")
HTML_TYPES = ("text/html", "application/xhtml+xml")


def _charset(content_type: str) -> str:
    for part in content_type.split(";")[1:]:
        k, _, v = part.strip().partition("=")
        if k.strip().lower() == "charset":
            return v.strip().strip("\"'") or "utf-8"
    return "utf-8"


def _decode(body: bytes, content_type: str) -> str:
    try:
        text = body.decode(_charset(content_type), errors="replace")
    except LookupError:
        text = body.decode("utf-8", errors="replace")
    return text.removeprefix("\ufeff")


async def fetch_text(
    client: httpx.AsyncClient,
    guard: NetGuard,
    url: str,
    *,
    max_chars: int,
    max_bytes: int,
    user_agent: str,
) -> pb.FetchResult:
    """Follow redirects manually, re-validating every hop, and extract text."""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        target = await guard.check(current)
        parts = urlsplit(current)
        try:
            ip = ipaddress.ip_address(target.ip)
        except ValueError as e:  # pragma: no cover - guard guarantees an IP
            raise LionSearchError("upstream_error", "bad address") from e
        ip_host = f"[{ip}]" if ip.version == 6 else str(ip)
        pinned = parts._replace(netloc=f"{ip_host}:{target.port}").geturl()
        default_port = 443 if target.scheme == "https" else 80
        host_header = target.host if target.port == default_port else f"{target.host}:{target.port}"
        try:
            async with client.stream(
                "GET",
                pinned,
                headers={
                    "Host": host_header,
                    "User-Agent": user_agent,
                    "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.1",
                },
                extensions={"sni_hostname": target.host},
            ) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    location = resp.headers.get("location")
                    if not location:
                        raise LionSearchError("upstream_error", "redirect without Location header")
                    current = urljoin(current, location)
                    continue
                return await _read(resp, url, current, max_chars, max_bytes)
        except httpx.TimeoutException as e:
            raise LionSearchError("timeout", f"timed out fetching {current}") from e
        except httpx.HTTPError as e:
            raise LionSearchError(
                "upstream_error", f"could not fetch {current}: {type(e).__name__}"
            ) from e
    raise LionSearchError("fetch_blocked", f"too many redirects (more than {MAX_REDIRECTS})")


async def _read(
    resp: httpx.Response, url: str, final_url: str, max_chars: int, max_bytes: int
) -> pb.FetchResult:
    status = resp.status_code
    if status == 429:
        raise LionSearchError("rate_limited", f"{final_url} returned HTTP 429", status=status)
    if status in (401, 403, 451):
        raise LionSearchError(
            "fetch_blocked", f"{final_url} refused access (HTTP {status})", status=status
        )
    if status >= 400:
        raise LionSearchError(
            "upstream_error", f"{final_url} returned HTTP {status}", status=status
        )

    ctype = resp.headers.get("content-type", "")
    base_type = ctype.split(";")[0].strip().lower()
    if not (base_type.startswith("text/") or base_type in HTML_TYPES):
        raise LionSearchError(
            "fetch_blocked",
            f"unsupported content type {base_type or 'unknown'!r}; only text/* is read",
        )
    declared = resp.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes:
        raise LionSearchError("fetch_blocked", f"response is larger than {max_bytes} bytes")
    chunks: list[bytes] = []
    total = 0
    async for chunk in resp.aiter_bytes():  # decoded, so the cap bounds expanded size
        total += len(chunk)
        if total > max_bytes:
            raise LionSearchError("fetch_blocked", f"response is larger than {max_bytes} bytes")
        chunks.append(chunk)
    body = b"".join(chunks)

    decoded = _decode(body, ctype)
    if base_type in HTML_TYPES:
        title, text = html_to_text(decoded)
    else:
        title, text = None, _TRIM.sub("", decoded)
    out = pb.FetchResult(
        url=url,
        final_url=final_url,
        status=status,
        content_type=base_type,
        text=text[:max_chars],
        truncated=len(text) > max_chars,
        original_length=len(text),
    )
    if title:
        out.title = title
    return out
