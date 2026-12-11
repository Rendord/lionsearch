from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from lionsearch import LionSearch, Redactor
from lionsearch_mcp.app import App, normalize_query, wrap_untrusted
from lionsearch_mcp.db import Store, connect
from lionsearch_mcp.logs import Logger

from .fake_brave import FakeBrave


@pytest.fixture
async def app(brave: FakeBrave, key: str, tmp_path: Path) -> AsyncIterator[App]:
    red = Redactor([key])
    client = LionSearch(key, base_url=f"{brave.base}/res/v1", allow_addresses=["127.0.0.1"])
    a = App(
        client=client,
        store=Store(connect(tmp_path / "db.sqlite"), red),
        logger=Logger("sess_test", red, "debug"),
        redactor=red,
        session_id="sess_test",
    )
    a.start_session()
    yield a
    await client.aclose()


async def call(app: App, tool: str, **args: object) -> tuple[dict[str, object], bool]:
    r = await app.call(tool, dict(args))
    return json.loads(r.text), r.is_error


async def test_search_returns_compact_and_stores_full(app: App) -> None:
    out, err = await call(app, "search", q="rust ownership", count=3)
    assert not err
    assert re.fullmatch(r"srch_[0-9a-f]{12}", str(out["search_id"]))
    results = out["results"]
    assert isinstance(results, list)
    assert set(results[0]) <= {"title", "url", "snippet", "age"}
    assert out["result_count"] == 2

    full, err = await call(app, "get_search", search_id=out["search_id"])
    assert not err
    response = full["response"]
    assert isinstance(response, dict)
    assert response["results"][0]["extraSnippets"]  # omitted from the compact view
    assert response["results"][0]["pageAge"]


async def test_search_news_and_filters(app: App) -> None:
    n, _ = await call(app, "search_news", q="mars", freshness="pw")
    w, _ = await call(app, "search", q="Mars  Rover")
    assert n["kind"] == "news" and w["kind"] == "web"
    listed, _ = await call(app, "list_searches", query_contains="MARS")
    assert listed["count"] == 2
    listed, _ = await call(app, "list_searches", query_contains="rover", limit=1)
    assert listed["count"] == 1
    listed, _ = await call(app, "list_searches", since="2999-01-01")
    assert listed["count"] == 0
    listed, _ = await call(app, "list_searches", since="1h")
    assert listed["count"] == 2
    listed, _ = await call(app, "list_searches", session_id="other")
    assert listed["count"] == 0
    listed, _ = await call(app, "list_searches", query_contains="100%")  # wildcard is literal
    assert listed["count"] == 0
    got, _ = await call(app, "get_search", search_id=n["search_id"])
    assert got["freshness"] == "pw"


async def test_list_sessions(app: App) -> None:
    await call(app, "search", q="x")
    sessions, err = await call(app, "list_sessions")
    assert not err
    s = sessions["sessions"]
    assert isinstance(s, list) and s[0]["session_id"] == "sess_test"
    assert s[0]["search_count"] == 1 and s[0]["current"] is True and s[0]["server"] == "python"


async def test_get_html_wraps_untrusted_and_stores(app: App, brave: FakeBrave) -> None:
    out, err = await call(app, "get_html", url=f"{brave.base}/page", max_chars=50)
    assert not err
    text = str(out["text"])
    assert text.startswith('<untrusted_web_content source="')
    assert text.endswith("</untrusted_web_content>")
    assert out["truncated"] is True and out["title"] == "Hello & welcome"
    full, err = await call(app, "get_search", search_id=out["fetch_id"])
    assert not err and full["fetch_id"] == out["fetch_id"]


async def test_untrusted_marker_cannot_be_closed_early(app: App, brave: FakeBrave) -> None:
    out, _ = await call(app, "get_html", url=f"{brave.base}/evil")
    assert str(out["text"]).count("</untrusted_web_content>") == 1
    assert wrap_untrusted('http://x/"><b>', "a").count("<b>") == 0


async def test_get_html_blocks_private(brave: FakeBrave, key: str, tmp_path: Path) -> None:
    red = Redactor([key])
    client = LionSearch(key, base_url=f"{brave.base}/res/v1")
    a = App(client, Store(connect(tmp_path / "d.sqlite"), red), Logger("s", red, "error"), red, "s")
    a.start_session()
    out, err = await call(a, "get_html", url=f"{brave.base}/page")
    assert err and out["error"]["kind"] == "fetch_blocked"  # type: ignore[index]
    out, err = await call(a, "get_html", url="file:///etc/passwd")
    assert err and out["error"]["kind"] == "fetch_blocked"  # type: ignore[index]
    await client.aclose()


@pytest.mark.parametrize(("q", "kind"), [("ratelimit", "rate_limited"), ("boom", "upstream_error")])
async def test_upstream_failures_are_tool_errors(app: App, q: str, kind: str) -> None:
    out, err = await call(app, "search", q=q)
    assert err
    e = out["error"]
    assert isinstance(e, dict) and e["kind"] == kind and e["message"]
    row = app.store.conn.execute("SELECT * FROM tool_calls ORDER BY rowid DESC").fetchone()
    assert row["is_error"] == 1 and row["error_kind"] == kind


@pytest.mark.parametrize(
    ("tool", "args"),
    [
        ("search", {}),
        ("search", {"q": 5}),
        ("search", {"q": "a", "count": 99}),
        ("search", {"q": "a", "bogus": 1}),
        ("search_news", {"q": "a", "freshness": "x"}),
        ("get_search", {"search_id": "srch_missing"}),
        ("list_searches", {"since": "yesterday"}),
        ("list_searches", {"limit": 0}),
        ("nope", {}),
        ("get_html", {"url": ""}),
    ],
)
async def test_invalid_args(app: App, tool: str, args: dict[str, object]) -> None:
    out, err = await call(app, tool, **args)
    assert err and out["error"]["kind"] == "invalid_args"  # type: ignore[index]


async def test_audit_log_row(app: App) -> None:
    await call(app, "search", q="audit me", region="us")
    row = app.store.conn.execute("SELECT * FROM tool_calls WHERE tool='search'").fetchone()
    assert json.loads(row["args_json"]) == {"q": "audit me", "region": "us"}
    assert row["is_error"] == 0 and row["upstream_ms"] is not None
    assert row["response_chars"] > 0 and row["session_id"] == "sess_test"
    assert row["rl_remaining"] == "0, 14990" and row["rl_limit"] == "1, 15000"


async def test_secret_never_stored(
    app: App, key: str, brave: FakeBrave, capfd: pytest.CaptureFixture[str]
) -> None:
    await call(app, "search", q=f"find {key} please")  # key typed into a query
    await call(app, "get_html", url=f"{brave.base}/page?x={key}")
    for table in ("sessions", "searches", "fetches", "tool_calls"):
        for row in app.store.conn.execute(f"SELECT * FROM {table}"):
            assert key not in " ".join(str(v) for v in tuple(row))
    err = capfd.readouterr().err
    assert key not in err
    assert err.strip(), "expected structured logs on stderr"


async def test_logs_are_json_with_required_fields(
    app: App, capfd: pytest.CaptureFixture[str]
) -> None:
    await call(app, "search", q="logme")
    lines = [json.loads(x) for x in capfd.readouterr().err.splitlines() if x.strip()]
    rec = next(x for x in lines if x["event"] == "tool_call")
    for field in ("ts", "level", "session_id", "call_id", "tool", "event", "duration_ms"):
        assert field in rec
    assert rec["session_id"] == "sess_test" and rec["tool"] == "search"


def test_normalize_query() -> None:
    assert normalize_query("  Hello\t WORLD \n") == "hello world"
