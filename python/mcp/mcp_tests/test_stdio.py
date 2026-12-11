"""End-to-end over a real stdio subprocess."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .fake_brave import ROOT, FakeBrave

EXPECTED_TOOLS = {
    "search",
    "search_news",
    "get_html",
    "get_search",
    "list_searches",
    "list_sessions",
}


def server_env(brave: FakeBrave, key: str, db: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "BRAVE_SEARCH_API_KEY"}
    env.update(
        BRAVE_SEARCH_API_KEY=key,
        LIONSEARCH_DB_PATH=str(db),
        LIONSEARCH_BRAVE_BASE_URL=f"{brave.base}/res/v1",
        LIONSEARCH_UNSAFE_ALLOW_PRIVATE_NETWORKS="1",
        LIONSEARCH_LOG_LEVEL="debug",
    )
    return env


async def test_scripted_client_lists_and_calls_tools(
    brave: FakeBrave, key: str, tmp_path: Path
) -> None:
    db = tmp_path / "e2e.sqlite"
    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "lionsearch_mcp"],
        env=server_env(brave, key, db),
        cwd=tmp_path,
    )
    with (tmp_path / "stderr.log").open("w+") as errlog:
        async with stdio_client(params, errlog=errlog) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                assert {t.name for t in tools} == EXPECTED_TOOLS
                shared = json.loads((ROOT / "schema/tools.json").read_text("utf-8"))
                assert {t.name: t.inputSchema for t in tools} == {
                    t["name"]: t["inputSchema"] for t in shared
                }
                res = await session.call_tool("search", {"q": "hello"})
                assert not res.isError
                body = json.loads(res.content[0].text)  # type: ignore[union-attr]
                assert body["results"]
                bad = await session.call_tool("search", {"q": "ratelimit"})
                assert bad.isError
                assert json.loads(bad.content[0].text)["error"]["kind"] == "rate_limited"  # type: ignore[union-attr]
                page = await session.call_tool("get_html", {"url": f"{brave.base}/page"})
                assert not page.isError
        errlog.seek(0)
        stderr = errlog.read()
    assert key not in stderr
    events = [json.loads(line)["event"] for line in stderr.splitlines() if line.startswith("{")]
    assert "session_start" in events and "tool_call" in events
    assert key.encode() not in db.read_bytes()
    wal = db.with_name(db.name + "-wal")
    if wal.exists():
        assert key.encode() not in wal.read_bytes()


def test_stdout_carries_only_protocol_messages(brave: FakeBrave, key: str, tmp_path: Path) -> None:
    msgs: list[dict[str, Any]] = [
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "t", "version": "0"},
            },
        },
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "search", "arguments": {"q": "hello"}},
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "search", "arguments": {"q": "boom"}},
        },
    ]
    proc = subprocess.Popen(
        [sys.executable, "-m", "lionsearch_mcp"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=tmp_path,
        env=server_env(brave, key, tmp_path / "p.sqlite"),
    )
    assert proc.stdin and proc.stdout and proc.stderr
    lines: list[str] = []
    try:
        for m in msgs:
            proc.stdin.write(json.dumps(m) + "\n")
            proc.stdin.flush()
            if "id" in m:  # wait for the reply so stdin stays open until it arrives
                lines.append(proc.stdout.readline())
        proc.stdin.close()
        lines.extend(proc.stdout.read().splitlines())
        stderr = proc.stderr.read()
        proc.wait(timeout=30)
    finally:
        proc.kill()
    lines = [x for x in lines if x.strip()]
    assert len(lines) == 4  # initialize, tools/list, two tool calls
    for line in lines:
        obj = json.loads(line)  # every stdout line must be JSON-RPC
        assert obj["jsonrpc"] == "2.0" and "id" in obj
    assert "session_start" in stderr
    assert key not in "".join(lines) + stderr


def test_missing_key_exits_with_message(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k != "BRAVE_SEARCH_API_KEY"}
    env["LIONSEARCH_DB_PATH"] = str(tmp_path / "x.sqlite")
    proc = subprocess.run(
        [sys.executable, "-m", "lionsearch_mcp"],
        input="",
        capture_output=True,
        text=True,
        timeout=30,
        env=env,
        cwd=tmp_path,
    )
    assert proc.returncode == 2
    assert "BRAVE_SEARCH_API_KEY" in proc.stderr
    assert proc.stdout == ""


def test_dotenv_parsing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from lionsearch_mcp.config import load_dotenv

    f = tmp_path / "dotenv-sample"
    f.write_text('# c\nFOO_LS=bar\nexport QUOTED_LS="a b"\nKEPT_LS=new\n\nbad line\n')
    monkeypatch.delenv("FOO_LS", raising=False)
    monkeypatch.delenv("QUOTED_LS", raising=False)
    monkeypatch.setenv("KEPT_LS", "existing")
    load_dotenv(f)
    import os

    assert os.environ["FOO_LS"] == "bar" and os.environ["QUOTED_LS"] == "a b"
    assert os.environ["KEPT_LS"] == "existing"  # real environment wins
    monkeypatch.delenv("FOO_LS")
    monkeypatch.delenv("QUOTED_LS")
