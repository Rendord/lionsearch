"""Anti-corruption layer: raw Brave JSON -> lionsearch.v1 messages.

Brave payloads are treated as untrusted and loosely typed. Anything missing or
of an unexpected type is dropped rather than raising.
"""

from __future__ import annotations

from typing import Any

from lionsearch.text import clean_text
from lionsearch.v1 import lionsearch_pb2 as pb


def _str(value: Any) -> str | None:
    """Non-empty string or None."""
    if isinstance(value, str) and value != "":
        return value
    return None


def _clean(value: Any) -> str:
    return clean_text(value) if isinstance(value, str) else ""


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _map_result(raw: Any, kind: int) -> pb.SearchResult | None:
    r = _dict(raw)
    url = _str(r.get("url"))
    if url is None:
        return None
    out = pb.SearchResult(
        title=_clean(r.get("title")),
        url=url,
        snippet=_clean(r.get("description")),
    )
    if (v := _str(r.get("age"))) is not None:
        out.age = v
    if (v := _str(r.get("page_age"))) is not None:
        out.page_age = v
    if (v := _str(_dict(r.get("meta_url")).get("hostname"))) is not None:
        out.hostname = v
    if (v := _str(r.get("language"))) is not None:
        out.language = v
    extras = r.get("extra_snippets")
    if isinstance(extras, list):
        for e in extras:
            if (c := _clean(e)) != "":
                out.extra_snippets.append(c)
    if (v := _str(_dict(r.get("thumbnail")).get("src"))) is not None:
        out.thumbnail_url = v
    if kind == pb.SEARCH_KIND_NEWS:
        if (v := _str(r.get("source"))) is not None:
            out.source = clean_text(v)
        if isinstance(r.get("breaking"), bool):
            out.breaking = r["breaking"]
    return out


def _map_response(body: Any, results: Any, kind: int) -> pb.SearchResponse:
    b = _dict(body)
    q = _dict(b.get("query"))
    original = q.get("original")
    resp = pb.SearchResponse(
        kind=kind,  # type: ignore[arg-type]
        query=original if isinstance(original, str) else "",
        more_results_available=q.get("more_results_available") is True,
    )
    altered = _str(q.get("altered"))
    if altered is not None and altered != resp.query:
        resp.altered_query = altered
    if isinstance(results, list):
        for raw in results:
            mapped = _map_result(raw, kind)
            if mapped is not None:
                resp.results.append(mapped)
    return resp


def map_web(body: Any) -> pb.SearchResponse:
    return _map_response(body, _dict(_dict(body).get("web")).get("results"), pb.SEARCH_KIND_WEB)


def map_news(body: Any) -> pb.SearchResponse:
    return _map_response(body, _dict(body).get("results"), pb.SEARCH_KIND_NEWS)
