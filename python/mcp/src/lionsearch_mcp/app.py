"""Tool logic, independent of the MCP transport."""

from __future__ import annotations

import json
import re
import time
import traceback
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from lionsearch import (
    LionSearch,
    LionSearchError,
    Redactor,
    ResponseMeta,
    from_canonical_json,
    pb,
    to_canonical_json,
)

from lionsearch_mcp import __version__
from lionsearch_mcp.db import Store
from lionsearch_mcp.logs import Logger, now_iso
from lionsearch_mcp.timeparse import since_cutoff

DEFAULT_MAX_CHARS = 20_000
DEFAULT_LIST_LIMIT = 20
MAX_LIST_LIMIT = 200
_WS = re.compile(r"[ \t\n\f\v\r\u00a0]+")


def normalize_query(q: str) -> str:
    return _WS.sub(" ", q.lower()).strip(" ")


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def dumps(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def wrap_untrusted(url: str, text: str) -> str:
    """Mark fetched page text as untrusted data. The closing tag is neutralised in the body."""
    safe_url = url.replace('"', "%22").replace("<", "%3C").replace(">", "%3E")
    safe_url = safe_url.replace("\n", "%0A").replace("\r", "%0D")
    body = re.sub(r"</untrusted_web_content", "&lt;/untrusted_web_content", text, flags=re.I)
    return f'<untrusted_web_content source="{safe_url}">\n{body}\n</untrusted_web_content>'


# -- argument helpers -------------------------------------------------------


def _check_keys(args: dict[str, Any], allowed: set[str]) -> None:
    extra = sorted(set(args) - allowed)
    if extra:
        raise LionSearchError("invalid_args", f"unexpected argument(s): {', '.join(extra)}")


def _opt_str(args: dict[str, Any], key: str) -> str | None:
    v = args.get(key)
    if v is None:
        return None
    if not isinstance(v, str):
        raise LionSearchError("invalid_args", f"{key} must be a string")
    return v


def _req_str(args: dict[str, Any], key: str) -> str:
    v = _opt_str(args, key)
    if v is None or v.strip() == "":
        raise LionSearchError("invalid_args", f"{key} is required")
    return v


def _opt_int(args: dict[str, Any], key: str, lo: int, hi: int | None = None) -> int | None:
    v = args.get(key)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, int) or v < lo or (hi is not None and v > hi):
        rng = f"at least {lo}" if hi is None else f"an integer from {lo} to {hi}"
        raise LionSearchError("invalid_args", f"{key} must be {rng}")
    return v


# -- results ----------------------------------------------------------------


@dataclass
class Outcome:
    payload: dict[str, Any]
    meta: ResponseMeta | None = None


@dataclass
class ToolResult:
    text: str
    is_error: bool
    error_kind: str | None = None


@dataclass
class App:
    client: LionSearch
    store: Store
    logger: Logger
    redactor: Redactor
    session_id: str
    server: str = "python"
    _handlers: dict[str, Callable[[dict[str, Any], str], Awaitable[Outcome]]] = field(
        default_factory=dict, repr=False
    )

    def __post_init__(self) -> None:
        self._handlers = {
            "search": self._search,
            "search_news": self._search_news,
            "get_html": self._get_html,
            "get_search": self._get_search,
            "list_searches": self._list_searches,
            "list_sessions": self._list_sessions,
        }

    def start_session(self) -> None:
        self.store.add_session(self.session_id, now_iso(), self.server, __version__)
        self.logger.info("session_start", server=self.server, version=__version__)

    # -- dispatch / audit ------------------------------------------------

    async def call(self, tool: str, args: dict[str, Any] | None) -> ToolResult:
        args = args or {}
        call_id = new_id("call")
        started_at = now_iso()
        t0 = time.monotonic()
        meta: ResponseMeta | None = None
        error_kind: str | None = None
        self.logger.debug("tool_start", call_id=call_id, tool=tool)
        try:
            handler = self._handlers.get(tool)
            if handler is None:
                raise LionSearchError("invalid_args", f"unknown tool {tool!r}")
            outcome = await handler(args, call_id)
            meta = outcome.meta
            text = dumps(outcome.payload)
            is_error = False
        except LionSearchError as e:
            error_kind = e.kind
            text = dumps({"error": {"kind": e.kind, "message": self.redactor.redact(e.message)}})
            is_error = True
        except Exception as e:
            error_kind = "upstream_error"
            msg = self.redactor.redact(f"unexpected server error: {type(e).__name__}")
            self.logger.error(
                "tool_exception",
                call_id=call_id,
                tool=tool,
                trace=self.redactor.redact(traceback.format_exc()),
            )
            text = dumps({"error": {"kind": error_kind, "message": msg}})
            is_error = True
        duration_ms = int((time.monotonic() - t0) * 1000)
        rl = meta.rate_limit if meta else None
        try:
            self.store.add_tool_call(
                {
                    "call_id": call_id,
                    "session_id": self.session_id,
                    "tool": tool,
                    "args_json": self.redactor.redact(dumps(args)),
                    "started_at": started_at,
                    "duration_ms": duration_ms,
                    "upstream_ms": meta.upstream_ms if meta else None,
                    "is_error": 1 if is_error else 0,
                    "error_kind": error_kind,
                    "response_chars": len(text),
                    "rl_limit": rl.limit if rl and rl.HasField("limit") else None,
                    "rl_remaining": rl.remaining if rl and rl.HasField("remaining") else None,
                    "rl_reset": rl.reset if rl and rl.HasField("reset") else None,
                    "rl_policy": rl.policy if rl and rl.HasField("policy") else None,
                }
            )
        except Exception as e:
            self.logger.error("audit_write_failed", call_id=call_id, error=type(e).__name__)
        self.logger.info(
            "tool_call",
            call_id=call_id,
            tool=tool,
            duration_ms=duration_ms,
            upstream_ms=meta.upstream_ms if meta else None,
            is_error=is_error,
            error_kind=error_kind,
            response_chars=len(text),
        )
        return ToolResult(text, is_error, error_kind)

    # -- tools ---------------------------------------------------------------

    @staticmethod
    def _compact(resp: pb.SearchResponse) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for r in resp.results:
            item: dict[str, Any] = {"title": r.title, "url": r.url, "snippet": r.snippet}
            if r.HasField("age"):
                item["age"] = r.age
            out.append(item)
        return out

    async def _store_search(
        self,
        kind: str,
        call_id: str,
        q: str,
        lang: str | None,
        region: str | None,
        freshness: str | None,
        resp: pb.SearchResponse,
    ) -> Outcome:
        search_id = new_id("srch")
        self.store.add_search(
            {
                "search_id": search_id,
                "session_id": self.session_id,
                "call_id": call_id,
                "kind": kind,
                "query": q,
                "normalized_query": normalize_query(q),
                "lang": lang,
                "region": region,
                "freshness": freshness,
                "created_at": now_iso(),
                "result_count": len(resp.results),
                "response_json": to_canonical_json(resp),
            }
        )
        payload: dict[str, Any] = {
            "search_id": search_id,
            "session_id": self.session_id,
            "kind": kind,
            "query": resp.query,
            "result_count": len(resp.results),
            "more_results_available": resp.more_results_available,
            "results": self._compact(resp),
        }
        if resp.HasField("altered_query"):
            payload["altered_query"] = resp.altered_query
        return Outcome(payload)

    async def _search(self, args: dict[str, Any], call_id: str) -> Outcome:
        _check_keys(args, {"q", "lang", "region", "count"})
        q, lang, region = _req_str(args, "q"), _opt_str(args, "lang"), _opt_str(args, "region")
        count = _opt_int(args, "count", 1, 20)
        res = await self.client.search(q, lang=lang, region=region, count=count)
        out = await self._store_search("web", call_id, q, lang, region, None, res.value)
        out.meta = res.meta
        return out

    async def _search_news(self, args: dict[str, Any], call_id: str) -> Outcome:
        _check_keys(args, {"q", "lang", "region", "count", "freshness"})
        q, lang, region = _req_str(args, "q"), _opt_str(args, "lang"), _opt_str(args, "region")
        count = _opt_int(args, "count", 1, 50)
        freshness = _opt_str(args, "freshness")
        res = await self.client.search_news(
            q, lang=lang, region=region, count=count, freshness=freshness
        )
        out = await self._store_search("news", call_id, q, lang, region, freshness, res.value)
        out.meta = res.meta
        return out

    async def _get_html(self, args: dict[str, Any], call_id: str) -> Outcome:
        _check_keys(args, {"url", "max_chars"})
        url = _req_str(args, "url")
        max_chars = _opt_int(args, "max_chars", 1) or DEFAULT_MAX_CHARS
        res = await self.client.fetch_text(url, max_chars=max_chars)
        fetch_id = new_id("fetch")
        v = res.value
        self.store.add_fetch(
            {
                "fetch_id": fetch_id,
                "session_id": self.session_id,
                "call_id": call_id,
                "url": url,
                "created_at": now_iso(),
                "response_json": to_canonical_json(v),
            }
        )
        payload: dict[str, Any] = {
            "fetch_id": fetch_id,
            "session_id": self.session_id,
            "url": v.url,
            "final_url": v.final_url,
            "status": v.status,
            "content_type": v.content_type,
            "truncated": v.truncated,
            "original_length": v.original_length,
            "text": wrap_untrusted(v.final_url, v.text),
        }
        if v.HasField("title"):
            payload["title"] = v.title
        return Outcome(payload, res.meta)

    async def _get_search(self, args: dict[str, Any], call_id: str) -> Outcome:
        _check_keys(args, {"search_id"})
        sid = _req_str(args, "search_id")
        if sid.startswith("fetch_"):
            frow = self.store.get_fetch(sid)
            if frow is None:
                raise LionSearchError("invalid_args", f"unknown fetch_id {sid!r}")
            fetched = from_canonical_json(pb.FetchResult, frow["response_json"])
            stored = json.loads(frow["response_json"])
            stored["text"] = wrap_untrusted(fetched.final_url, fetched.text)
            return Outcome(
                {
                    "fetch_id": sid,
                    "session_id": frow["session_id"],
                    "created_at": frow["created_at"],
                    "response": stored,
                }
            )
        row = self.store.get_search(sid)
        if row is None:
            raise LionSearchError("invalid_args", f"unknown search_id {sid!r}")
        payload: dict[str, Any] = {
            "search_id": row["search_id"],
            "session_id": row["session_id"],
            "kind": row["kind"],
            "query": row["query"],
            "created_at": row["created_at"],
            "response": json.loads(row["response_json"]),
        }
        for k in ("lang", "region", "freshness"):
            if row[k] is not None:
                payload[k] = row[k]
        return Outcome(payload)

    async def _list_searches(self, args: dict[str, Any], call_id: str) -> Outcome:
        _check_keys(args, {"query_contains", "session_id", "since", "limit"})
        since = _opt_str(args, "since")
        limit = _opt_int(args, "limit", 1, MAX_LIST_LIMIT) or DEFAULT_LIST_LIMIT
        rows = self.store.list_searches(
            _opt_str(args, "query_contains"),
            _opt_str(args, "session_id"),
            since_cutoff(since) if since else None,
            limit,
        )
        return Outcome(
            {
                "count": len(rows),
                "searches": [
                    {
                        "search_id": r["search_id"],
                        "session_id": r["session_id"],
                        "query": r["query"],
                        "kind": r["kind"],
                        "created_at": r["created_at"],
                        "result_count": r["result_count"],
                    }
                    for r in rows
                ],
            }
        )

    async def _list_sessions(self, args: dict[str, Any], call_id: str) -> Outcome:
        _check_keys(args, {"limit"})
        limit = _opt_int(args, "limit", 1, MAX_LIST_LIMIT) or DEFAULT_LIST_LIMIT
        rows = self.store.list_sessions(limit)
        return Outcome(
            {
                "count": len(rows),
                "sessions": [
                    {
                        "session_id": r["session_id"],
                        "started_at": r["started_at"],
                        "server": r["server"],
                        "version": r["version"],
                        "search_count": r["search_count"],
                        "fetch_count": r["fetch_count"],
                        "current": r["session_id"] == self.session_id,
                    }
                    for r in rows
                ],
            }
        )
