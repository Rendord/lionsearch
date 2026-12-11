from __future__ import annotations

import json
import pickle
from collections.abc import Callable

import httpx
import pytest
from lionsearch import LionSearch, LionSearchError, from_canonical_json, pb, to_canonical_json

KEY = "BSA-super-secret-key-12345"
BODY = {
    "query": {"original": "hello"},
    "web": {"results": [{"title": "T", "url": "https://x.example/", "description": "d"}]},
}


def make(handler: httpx.MockTransport | None = None, **kw: object) -> LionSearch:
    return LionSearch(KEY, http_client=httpx.AsyncClient(transport=handler), **kw)  # type: ignore[arg-type]


def mock(fn: Callable[[httpx.Request], httpx.Response]) -> httpx.MockTransport:
    return httpx.MockTransport(fn)


async def test_search_sends_params_and_token_and_parses_rate_limit() -> None:
    seen: dict[str, httpx.Request] = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["req"] = req
        return httpx.Response(
            200,
            json=BODY,
            headers={
                "X-RateLimit-Limit": "1, 15000",
                "X-RateLimit-Remaining": "0, 14999",
                "X-RateLimit-Reset": "1, 2500000",
                "X-RateLimit-Policy": "1;w=1, 15000;w=2592000",
            },
        )

    async with make(mock(handler)) as c:
        r = await c.search("hello world", lang="EN", region="us", count=5)
    req = seen["req"]
    assert req.url.path == "/res/v1/web/search"
    assert dict(req.url.params) == {
        "q": "hello world",
        "search_lang": "en",
        "country": "US",
        "count": "5",
    }
    assert req.headers["x-subscription-token"] == KEY
    assert r.value.results[0].title == "T"
    assert r.meta.rate_limit is not None
    assert r.meta.rate_limit.remaining == "0, 14999"
    assert r.meta.upstream_ms >= 0


async def test_news_params() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/res/v1/news/search"
        assert req.url.params["freshness"] == "pw"
        return httpx.Response(200, json={"query": {"original": "n"}, "results": []})

    async with make(mock(handler)) as c:
        r = await c.search_news("n", freshness="pw", count=50)
    assert r.value.kind == pb.SEARCH_KIND_NEWS


@pytest.mark.parametrize(
    "kwargs",
    [
        {"q": ""},
        {"q": "  "},
        {"q": "x" * 401},
        {"q": "a", "count": 0},
        {"q": "a", "count": 21},
        {"q": "a", "lang": "english"},
        {"q": "a", "region": "USA"},
    ],
)
async def test_invalid_args(kwargs: dict[str, object]) -> None:
    async with make(mock(lambda r: httpx.Response(200, json=BODY))) as c:
        with pytest.raises(LionSearchError) as ei:
            await c.search(**kwargs)  # type: ignore[arg-type]
    assert ei.value.kind == "invalid_args"


async def test_news_freshness_validation() -> None:
    async with make(mock(lambda r: httpx.Response(200, json=BODY))) as c:
        with pytest.raises(LionSearchError) as ei:
            await c.search_news("a", freshness="yesterday")
    assert ei.value.kind == "invalid_args"


@pytest.mark.parametrize(
    ("status", "kind"),
    [
        (429, "rate_limited"),
        (401, "upstream_error"),
        (403, "upstream_error"),
        (422, "invalid_args"),
        (500, "upstream_error"),
        (503, "upstream_error"),
    ],
)
async def test_status_mapping(status: int, kind: str) -> None:
    async with make(mock(lambda r: httpx.Response(status, text="boom"))) as c:
        with pytest.raises(LionSearchError) as ei:
            await c.search("a")
    assert ei.value.kind == kind
    assert KEY not in str(ei.value)


async def test_timeout_and_network_errors() -> None:
    def timeout(req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=req)

    def conn(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=req)

    async with make(mock(timeout)) as c:
        with pytest.raises(LionSearchError) as ei:
            await c.search("a")
    assert ei.value.kind == "timeout"
    async with make(mock(conn)) as c:
        with pytest.raises(LionSearchError) as ei:
            await c.search("a")
    assert ei.value.kind == "upstream_error"


async def test_non_json_response() -> None:
    async with make(mock(lambda r: httpx.Response(200, text="<html>"))) as c:
        with pytest.raises(LionSearchError) as ei:
            await c.search("a")
    assert ei.value.kind == "upstream_error"


def test_api_key_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BRAVE_SEARCH_API_KEY", raising=False)
    with pytest.raises(LionSearchError) as ei:
        LionSearch()
    assert ei.value.kind == "invalid_args"
    monkeypatch.setenv("BRAVE_SEARCH_API_KEY", "from-env-key-9999")
    c = LionSearch()
    assert "from-env-key-9999" not in repr(c)


def test_key_never_in_repr_vars_or_pickle() -> None:
    c = LionSearch(KEY)
    assert KEY not in repr(c)
    assert KEY not in str(c)
    assert KEY not in repr(vars(c))
    with pytest.raises(TypeError):
        pickle.dumps(c._key)


async def test_key_not_in_exception_chain_text() -> None:
    def boom(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"failed with token {KEY}", request=req)

    async with make(mock(boom)) as c:
        with pytest.raises(LionSearchError) as ei:
            await c.search("a")
    import traceback

    rendered = "".join(traceback.format_exception(ei.value))
    assert KEY not in rendered


async def test_canonical_round_trip() -> None:
    async with make(mock(lambda r: httpx.Response(200, json=BODY))) as c:
        r = await c.search("hello")
    text = to_canonical_json(r.value)
    assert json.loads(text)["results"][0]["url"] == "https://x.example/"
    assert from_canonical_json(pb.SearchResponse, text) == r.value
