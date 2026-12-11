from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from lionsearch_mcp.db import connect
from lionsearch_mcp.stats import compute_stats, percentile, render


def seed(conn: sqlite3.Connection) -> None:
    conn.execute("INSERT INTO sessions VALUES ('s1','2026-01-01T00:00:00.000Z','python','0.1.0')")
    conn.execute(
        "INSERT INTO sessions VALUES ('s2','2026-01-01T01:00:00.000Z','typescript','0.1.0')"
    )
    calls = [
        ("search", 0, 100, "1, 15000", "0, 14000", "2026-01-01T00:00:00.000Z"),
        ("search", 0, 200, "1, 15000", "0, 13999", "2026-01-01T00:00:10.000Z"),
        ("search", 1, 300, None, None, "2026-01-01T00:00:20.000Z"),
        ("search", 0, 400, "1, 15000", "0, 13998", "2026-01-01T00:00:30.000Z"),
        ("get_html", 0, 50, None, None, "2026-01-01T00:00:40.000Z"),
        ("list_sessions", 0, None, None, None, "2026-01-01T00:00:50.000Z"),
    ]
    for i, (tool, err, up, lim, rem, at) in enumerate(calls):
        conn.execute(
            "INSERT INTO tool_calls VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                f"c{i}",
                "s1",
                tool,
                "{}",
                at,
                5,
                up,
                err,
                "upstream_error" if err else None,
                10,
                lim,
                rem,
                None,
                None,
            ),
        )
    searches = [
        ("a1", "s1", "web", "Rust", "rust", "2026-01-01T00:00:00.000Z"),
        ("a2", "s1", "web", "rust ", "rust", "2026-01-01T00:01:00.000Z"),
        ("a3", "s1", "news", "RUST", "rust", "2026-01-01T00:02:00.000Z"),
        ("a4", "s1", "web", "slow", "slow", "2026-01-01T00:00:00.000Z"),
        ("a5", "s1", "web", "slow", "slow", "2026-01-01T01:00:00.000Z"),
        ("a6", "s1", "web", "slow", "slow", "2026-01-01T02:00:00.000Z"),
        ("a7", "s2", "web", "rust", "rust", "2026-01-01T00:00:00.000Z"),
    ]
    for sid, sess, kind, q, nq, at in searches:
        conn.execute(
            "INSERT INTO searches VALUES (?,?,?,?,?,?,NULL,NULL,NULL,?,0,'{}')",
            (sid, sess, "c0", kind, q, nq, at),
        )
    conn.commit()


@pytest.fixture
def db(tmp_path: Path) -> Path:
    p = tmp_path / "stats.sqlite"
    c = connect(p)
    seed(c)
    c.close()
    return p


def test_percentile_nearest_rank() -> None:
    assert percentile([], 50) is None
    assert percentile([5], 95) == 5
    assert percentile([1, 2, 3, 4], 50) == 2
    assert percentile([1, 2, 3, 4], 95) == 4
    assert percentile(list(range(1, 101)), 95) == 95


def test_compute_stats(db: Path) -> None:
    s = compute_stats(connect(db, read_only=True))
    assert s["totals"] == {"calls": 6, "errors": 1, "error_ratio": "0.1667"}
    search = s["tools"]["search"]
    assert search["calls"] == 4 and search["errors"] == 1 and search["error_ratio"] == "0.2500"
    assert search["upstream_p50_ms"] == 200 and search["upstream_p95_ms"] == 400
    assert s["tools"]["list_sessions"]["upstream_p50_ms"] is None
    assert s["quota"] == {
        "as_of": "2026-01-01T00:00:30.000Z",
        "limit": "1, 15000",
        "remaining": "0, 13998",
        "last_window_remaining": 13998,
    }
    # only the 3x "rust" in s1 inside 10 minutes; "slow" is spread over hours; s2 has one
    assert s["loops"] == [
        {
            "session_id": "s1",
            "query": "rust",
            "count": 3,
            "first_at": "2026-01-01T00:00:00.000Z",
            "last_at": "2026-01-01T00:02:00.000Z",
        }
    ]


def test_loop_threshold_and_window(db: Path) -> None:
    conn = connect(db, read_only=True)
    assert compute_stats(conn, loop_threshold=4)["loops"] == []
    wide = compute_stats(conn, loop_threshold=3, loop_window="3h")
    assert {x["query"] for x in wide["loops"]} == {"rust", "slow"}


def test_since_filters(db: Path) -> None:
    conn = connect(db, read_only=True)
    now = datetime(2026, 1, 1, 0, 1, 0, tzinfo=timezone.utc)
    s = compute_stats(conn, since="30s", now=now)  # cutoff 00:00:30
    assert s["totals"]["calls"] == 3 and s["since"] == "2026-01-01T00:00:30.000Z"
    assert compute_stats(conn, since="2026-01-02")["totals"]["calls"] == 0


def test_cli_stats_outputs_json(db: Path, tmp_path: Path) -> None:
    out = subprocess.run(
        [sys.executable, "-m", "lionsearch_mcp", "stats", "--db", str(db)],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=tmp_path,
        check=True,
    ).stdout
    assert json.loads(out)["totals"]["calls"] == 6
    assert out.strip() == render(compute_stats(connect(db, read_only=True)))


def test_cli_stats_bad_since(db: Path, tmp_path: Path) -> None:
    p = subprocess.run(
        [sys.executable, "-m", "lionsearch_mcp", "stats", "--db", str(db), "--since", "soon"],
        capture_output=True,
        text=True,
        timeout=30,
        cwd=tmp_path,
    )
    assert (p.returncode == 2 and "duration" in p.stderr) or "ISO" in p.stderr
