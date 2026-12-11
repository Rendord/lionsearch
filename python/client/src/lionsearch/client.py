"""Async Brave Search client."""

from __future__ import annotations

import os
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from types import TracebackType
from typing import Any, Generic, TypeVar

import httpx

from lionsearch import __version__
from lionsearch.errors import LionSearchError
from lionsearch.fetch import fetch_text
from lionsearch.mapping import map_news, map_web
from lionsearch.netguard import NetGuard
from lionsearch.redact import Redactor
from lionsearch.v1 import lionsearch_pb2 as pb

DEFAULT_BASE_URL = "https://api.search.brave.com/res/v1"
ENV_API_KEY = "BRAVE_SEARCH_API_KEY"
MAX_QUERY_CHARS = 400
MAX_COUNT = {"web": 20, "news": 50}

_LANG_RE = re.compile(r"^[A-Za-z]{2}(-[A-Za-z]{2,4})?$")
_REGION_RE = re.compile(r"^([A-Za-z]{2}|ALL)$", re.IGNORECASE)
_FRESHNESS_RE = re.compile(r"^(pd|pw|pm|py|\d{4}-\d{2}-\d{2}to\d{4}-\d{2}-\d{2})$")

T = TypeVar("T")


class _Secret:
    """Holds a credential; never reveals it through repr/str/pickling."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def __repr__(self) -> str:
        return "<secret>"

    __str__ = __repr__

    def __reduce__(self) -> tuple[Any, ...]:
        raise TypeError("secrets cannot be pickled")


@dataclass(frozen=True)
class ResponseMeta:
    """Out-of-band details about the upstream call."""

    upstream_ms: int
    rate_limit: pb.RateLimit | None = None


@dataclass(frozen=True)
class Result(Generic[T]):
    value: T
    meta: ResponseMeta


def _rate_limit(headers: Mapping[str, str]) -> pb.RateLimit | None:
    rl = pb.RateLimit()
    found = False
    for field, header in (
        ("limit", "x-ratelimit-limit"),
        ("remaining", "x-ratelimit-remaining"),
        ("reset", "x-ratelimit-reset"),
        ("policy", "x-ratelimit-policy"),
    ):
        value = headers.get(header)
        if value:
            setattr(rl, field, value)
            found = True
    return rl if found else None


class LionSearch:
    """Brave web search, news search and URL fetch-to-text.

    ``api_key`` falls back to the ``BRAVE_SEARCH_API_KEY`` environment variable.
    The key is only ever sent to ``base_url``; page fetches use a separate HTTP
    client that carries no credentials.
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 10.0,
        fetch_timeout: float = 15.0,
        fetch_max_bytes: int = 5 * 1024 * 1024,
        http_client: httpx.AsyncClient | None = None,
        fetch_client: httpx.AsyncClient | None = None,
        allow_private_networks: bool = False,
        allow_addresses: Iterable[str] = (),
    ) -> None:
        key = api_key if api_key is not None else os.environ.get(ENV_API_KEY)
        if not key:
            raise LionSearchError(
                "invalid_args", f"no Brave API key: pass api_key or set {ENV_API_KEY}"
            )
        self._key = _Secret(key)
        self._redactor = Redactor([key])
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._fetch_max_bytes = fetch_max_bytes
        self._user_agent = f"lionsearch/{__version__}"
        self._guard = NetGuard(
            allow_private_networks=allow_private_networks, allow_addresses=allow_addresses
        )
        self._http = http_client or httpx.AsyncClient(timeout=timeout)
        self._owns_http = http_client is None
        # trust_env=False: never route page fetches through ambient proxies, which
        # would bypass address validation.
        self._fetcher = fetch_client or httpx.AsyncClient(timeout=fetch_timeout, trust_env=False)
        self._owns_fetcher = fetch_client is None

    def __repr__(self) -> str:
        return f"LionSearch(base_url={self._base_url!r}, api_key=<secret>)"

    async def __aenter__(self) -> LionSearch:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()
        if self._owns_fetcher:
            await self._fetcher.aclose()

    # -- public API ---------------------------------------------------------

    async def search(
        self,
        q: str,
        *,
        lang: str | None = None,
        region: str | None = None,
        count: int | None = None,
    ) -> Result[pb.SearchResponse]:
        params = self._params("web", q, lang, region, count, None)
        body, meta = await self._get("/web/search", params)
        return Result(map_web(body), meta)

    async def search_news(
        self,
        q: str,
        *,
        lang: str | None = None,
        region: str | None = None,
        count: int | None = None,
        freshness: str | None = None,
    ) -> Result[pb.SearchResponse]:
        params = self._params("news", q, lang, region, count, freshness)
        body, meta = await self._get("/news/search", params)
        return Result(map_news(body), meta)

    async def fetch_text(self, url: str, *, max_chars: int = 20_000) -> Result[pb.FetchResult]:
        if max_chars < 1:
            raise LionSearchError("invalid_args", "max_chars must be at least 1")
        start = time.monotonic()
        try:
            value = await fetch_text(
                self._fetcher,
                self._guard,
                url,
                max_chars=max_chars,
                max_bytes=self._fetch_max_bytes,
                user_agent=self._user_agent,
            )
        except LionSearchError as e:
            raise LionSearchError(
                e.kind, self._redactor.redact(e.message), status=e.status
            ) from None
        return Result(value, ResponseMeta(upstream_ms=int((time.monotonic() - start) * 1000)))

    # -- internals ----------------------------------------------------------

    @staticmethod
    def _params(
        kind: str,
        q: str,
        lang: str | None,
        region: str | None,
        count: int | None,
        freshness: str | None,
    ) -> dict[str, str]:
        if not isinstance(q, str) or not q.strip():
            raise LionSearchError("invalid_args", "q must be a non-empty string")
        if len(q) > MAX_QUERY_CHARS:
            raise LionSearchError("invalid_args", f"q must be at most {MAX_QUERY_CHARS} characters")
        params = {"q": q}
        if lang is not None:
            if not _LANG_RE.match(lang):
                raise LionSearchError(
                    "invalid_args", f"lang {lang!r} is not a language code like 'en'"
                )
            params["search_lang"] = lang.lower()
        if region is not None:
            if not _REGION_RE.match(region):
                raise LionSearchError(
                    "invalid_args", f"region {region!r} is not a 2-letter country code like 'US'"
                )
            params["country"] = region.upper()
        if count is not None:
            limit = MAX_COUNT[kind]
            if isinstance(count, bool) or not isinstance(count, int) or not 1 <= count <= limit:
                raise LionSearchError("invalid_args", f"count must be an integer from 1 to {limit}")
            params["count"] = str(count)
        if freshness is not None:
            if not _FRESHNESS_RE.match(freshness):
                raise LionSearchError(
                    "invalid_args",
                    "freshness must be pd, pw, pm, py or a range like 2026-01-01to2026-01-31",
                )
            params["freshness"] = freshness
        return params

    async def _get(self, path: str, params: dict[str, str]) -> tuple[Any, ResponseMeta]:
        start = time.monotonic()
        try:
            resp = await self._http.get(
                f"{self._base_url}{path}",
                params=params,
                headers={
                    "Accept": "application/json",
                    "X-Subscription-Token": self._key.reveal(),
                    "User-Agent": self._user_agent,
                },
            )
        except httpx.TimeoutException:
            raise LionSearchError(
                "timeout", f"Brave did not respond within {self._timeout:g}s; try again"
            ) from None
        except httpx.HTTPError as e:
            raise LionSearchError(
                "upstream_error", f"could not reach Brave Search ({type(e).__name__})"
            ) from None
        meta = ResponseMeta(
            upstream_ms=int((time.monotonic() - start) * 1000),
            rate_limit=_rate_limit(resp.headers),
        )
        status = resp.status_code
        if status == 429:
            reset = resp.headers.get("x-ratelimit-reset")
            hint = f" (quota resets in {reset}s)" if reset else ""
            raise LionSearchError(
                "rate_limited",
                f"Brave rate limit or quota reached{hint}; wait before retrying",
                status=status,
            )
        if status in (401, 403):
            raise LionSearchError(
                "upstream_error",
                f"Brave rejected the API key (HTTP {status}); check BRAVE_SEARCH_API_KEY and plan",
                status=status,
            )
        if status in (400, 422):
            raise LionSearchError(
                "invalid_args",
                f"Brave rejected the request parameters (HTTP {status})",
                status=status,
            )
        if status >= 400:
            raise LionSearchError("upstream_error", f"Brave returned HTTP {status}", status=status)
        try:
            return resp.json(), meta
        except ValueError:
            raise LionSearchError("upstream_error", "Brave returned a non-JSON response") from None
