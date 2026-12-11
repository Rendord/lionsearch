"""Both servers against one database and one fake Brave: same output, shared schema.

Needs the TypeScript packages built (`npm run build --workspaces`).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp_tests.fake_brave import FakeBrave

ROOT = Path(__file__).resolve().parents[1]
TS_CLI = ROOT / "typescript" / "mcp" / "dist" / "cli.js"
KEY = "BSAtest-secret-key-0123456789"
LANGS = ("python", "typescript")


@pytest.fixture(scope="module")
def brave() -> Iterator[FakeBrave]:
    b = FakeBrave(KEY).start()
    yield b
    b.stop()


def command(lang: str) -> tuple[str, list[str]]:
    if lang == "python":
        return sys.executable, ["-m", "lionsearch_mcp"]
    assert TS_CLI.exists(), "build the TypeScript packages first: npm run build --workspaces"
    return "node", [str(TS_CLI)]


def env_for(brave: FakeBrave, db: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "BRAVE_SEARCH_API_KEY"}
    env.update(
        BRAVE_SEARCH_API_KEY=KEY,
        LIONSEARCH_DB_PATH=str(db),
        LIONSEARCH_BRAVE_BASE_URL=f"{brave.base}/res/v1",
        LIONSEARCH_UNSAFE_ALLOW_PRIVATE_NETWORKS="1",
        NODE_NO_WARNINGS="1",
    )
    return env


@asynccontextmanager
async def session(lang: str, brave: FakeBrave, db: Path, tmp: Path) -> AsyncIterator[ClientSession]:
    cmd, args = command(lang)
    params = StdioServerParameters(command=cmd, args=args, env=env_for(brave, db), cwd=tmp)
    with (tmp / f"{lang}.stderr").open("w") as errlog:
        async with stdio_client(params, errlog=errlog) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            yield s


async def call(s: ClientSession, tool: str, **args: Any) -> tuple[dict[str, Any], bool]:
    res = await s.call_tool(tool, args)
    return json.loads(res.content[0].text), bool(res.isError)  # type: ignore[union-attr]


ID = re.compile(r"\b(srch|fetch|sess|call)_[0-9a-f]{12}\b")
TS = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z")
PORT = re.compile(r"127\.0\.0\.1:\d+")


def normalise(obj: Any) -> str:
    text = json.dumps(obj, sort_keys=True, ensure_ascii=False)
    return PORT.sub("HOST", TS.sub("TS", ID.sub(lambda m: m.group(1) + "_ID", text)))


SCRIPT: list[tuple[str, dict[str, Any]]] = [
    ("search", {"q": "rust ownership", "count": 5, "lang": "EN", "region": "us"}),
    ("search_news", {"q": "mars mission", "freshness": "pw"}),
    ("search", {"q": "ratelimit"}),
    ("search", {"q": "boom"}),
    ("search", {"q": ""}),
    ("search", {"q": "a", "count": 99}),
    ("search", {"q": "a", "bogus": True}),
    ("get_html", {"url": "PAGE", "max_chars": 120}),
    ("get_html", {"url": "file:///etc/passwd"}),
    ("get_search", {"search_id": "srch_000000000000"}),
    ("list_searches", {"query_contains": "RUST"}),
    ("list_searches", {"since": "yesterday"}),
    ("list_sessions", {}),
    ("nope", {}),
]


async def run_script(lang: str, brave: FakeBrave, tmp: Path) -> list[Any]:
    db = tmp / f"{lang}.sqlite"
    out: list[Any] = []
    async with session(lang, brave, db, tmp) as s:
        first_search_id = ""
        for tool, args in SCRIPT:
            args = {k: (f"{brave.base}/page" if v == "PAGE" else v) for k, v in args.items()}
            body, err = await call(s, tool, **args)
            if tool == "search" and not err and not first_search_id:
                first_search_id = body["search_id"]
                full, _ = await call(s, "get_search", search_id=first_search_id)
                out.append(("get_search(first)", full, False))
            if tool == "get_html" and not err:
                full, _ = await call(s, "get_search", search_id=body["fetch_id"])
                out.append(("get_search(fetch)", full, False))
            out.append((tool, body, err))
    return out


async def test_both_servers_return_identical_output(brave: FakeBrave, tmp_path: Path) -> None:
    py = await run_script("python", brave, tmp_path)
    ts = await run_script("typescript", brave, tmp_path)
    assert len(py) == len(ts) > len(SCRIPT)
    for a, b in zip(py, ts, strict=True):
        assert a[0] == b[0]
        if a[0] == "list_sessions":  # differs by design (server name)
            a[1]["sessions"][0]["server"] = b[1]["sessions"][0]["server"] = "x"
        assert normalise(a) == normalise(b), a[0]


@pytest.mark.parametrize(("writer", "reader"), [("python", "typescript"), ("typescript", "python")])
async def test_database_written_by_one_server_is_read_by_the_other(
    brave: FakeBrave, tmp_path: Path, writer: str, reader: str
) -> None:
    db = tmp_path / "shared.sqlite"
    async with session(writer, brave, db, tmp_path) as s:
        w, _ = await call(s, "search", q="cross language")
        n, _ = await call(s, "search_news", q="cross news")
        h, _ = await call(s, "get_html", url=f"{brave.base}/page")
        stored_w, _ = await call(s, "get_search", search_id=w["search_id"])
        stored_h, _ = await call(s, "get_search", search_id=h["fetch_id"])
    async with session(reader, brave, db, tmp_path) as s:
        listed, err = await call(s, "list_searches", query_contains="cross")
        assert not err and listed["count"] == 2
        assert {x["search_id"] for x in listed["searches"]} == {w["search_id"], n["search_id"]}
        read_w, err = await call(s, "get_search", search_id=w["search_id"])
        assert not err and read_w == stored_w
        read_h, err = await call(s, "get_search", search_id=h["fetch_id"])
        assert not err and read_h == stored_h
        sessions, _ = await call(s, "list_sessions")
        by_server = {x["server"]: x for x in sessions["sessions"]}
        assert by_server[writer]["search_count"] == 2 and by_server[writer]["fetch_count"] == 1
        assert by_server[reader]["current"] is True


async def test_stats_output_is_identical_across_servers(brave: FakeBrave, tmp_path: Path) -> None:
    db = tmp_path / "stats.sqlite"
    for lang in LANGS:  # both servers contribute rows to the same audit log
        async with session(lang, brave, db, tmp_path) as s:
            for _ in range(3):
                await call(s, "search", q="  Repeat   ME ")
            await call(s, "search", q="boom")
            await call(s, "get_html", url=f"{brave.base}/page")
    outs = []
    for lang in LANGS:
        cmd, args = command(lang)
        proc = subprocess.run(
            [cmd, *args, "stats", "--db", str(db)],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
            env={**os.environ, "NODE_NO_WARNINGS": "1"},
        )
        outs.append(proc.stdout)
    assert outs[0] == outs[1]
    stats = json.loads(outs[0])
    assert stats["totals"]["calls"] == 10 and stats["totals"]["errors"] == 2
    assert stats["tools"]["search"]["calls"] == 8
    assert stats["quota"]["last_window_remaining"] == 14990
    assert {x["query"] for x in stats["loops"]} == {"repeat me"}
    for lang in LANGS:
        cmd, args = command(lang)
        proc = subprocess.run(
            [cmd, *args, "stats", "--db", str(db), "--since", "1h", "--loop-threshold", "4"],
            capture_output=True,
            text=True,
            timeout=60,
            check=True,
            env={**os.environ, "NODE_NO_WARNINGS": "1"},
        )
        assert json.loads(proc.stdout)["loops"] == []  # each session has only 3 repeats
