"""``lionsearch-mcp stats``: usage, latency, quota and loop detection from the audit log.

The algorithm and output are mirrored exactly by the TypeScript server.
"""

from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timezone
from typing import Any

from lionsearch_mcp.timeparse import parse_duration_seconds, parse_instant, since_cutoff


def percentile(sorted_values: list[int], p: int) -> int | None:
    """Nearest-rank percentile."""
    if not sorted_values:
        return None
    rank = math.ceil(p / 100 * len(sorted_values))
    return sorted_values[max(rank, 1) - 1]


def ratio(errors: int, calls: int) -> str:
    """errors/calls as a 4-decimal string, rounded half up with integer maths (float-free)."""
    scaled = (errors * 20000 + calls) // (2 * calls) if calls else 0
    return f"{scaled // 10000}.{scaled % 10000:04d}"


def _epoch_ms(ts: str) -> int:
    return int(parse_instant(ts).timestamp() * 1000)


def compute_stats(
    conn: sqlite3.Connection,
    *,
    since: str | None = None,
    loop_threshold: int = 3,
    loop_window: str = "10m",
    now: datetime | None = None,
) -> dict[str, Any]:
    cutoff = since_cutoff(since, now or datetime.now(timezone.utc)) if since else None
    window_ms = parse_duration_seconds(loop_window) * 1000

    cond, args = ("WHERE started_at >= ?", [cutoff]) if cutoff else ("", [])
    calls = conn.execute(
        f"SELECT tool, is_error, upstream_ms FROM tool_calls {cond} ORDER BY started_at, rowid",
        args,
    ).fetchall()

    per_tool: dict[str, dict[str, Any]] = {}
    for r in calls:
        t = per_tool.setdefault(r["tool"], {"calls": 0, "errors": 0, "lat": []})
        t["calls"] += 1
        t["errors"] += 1 if r["is_error"] else 0
        if r["upstream_ms"] is not None:
            t["lat"].append(r["upstream_ms"])

    tools: dict[str, Any] = {}
    for name in sorted(per_tool):
        t = per_tool[name]
        lat = sorted(t["lat"])
        tools[name] = {
            "calls": t["calls"],
            "errors": t["errors"],
            "error_ratio": ratio(t["errors"], t["calls"]),
            "upstream_p50_ms": percentile(lat, 50),
            "upstream_p95_ms": percentile(lat, 95),
        }
    total_calls = sum(t["calls"] for t in per_tool.values())
    total_errors = sum(t["errors"] for t in per_tool.values())

    q = conn.execute(
        "SELECT started_at, rl_limit, rl_remaining FROM tool_calls WHERE rl_remaining IS NOT NULL"
        f"{' AND started_at >= ?' if cutoff else ''} ORDER BY started_at DESC, rowid DESC LIMIT 1",
        args,
    ).fetchone()
    quota: dict[str, Any] | None = None
    if q:
        last = q["rl_remaining"].split(",")[-1].strip()
        quota = {
            "as_of": q["started_at"],
            "limit": q["rl_limit"],
            "remaining": q["rl_remaining"],
            "last_window_remaining": int(last) if last.isdigit() else None,
        }

    scond, sargs = ("WHERE created_at >= ?", [cutoff]) if cutoff else ("", [])
    rows = conn.execute(
        f"SELECT session_id, normalized_query, created_at FROM searches {scond}"
        " ORDER BY session_id, normalized_query, created_at, rowid",
        sargs,
    ).fetchall()
    groups: dict[tuple[str, str], list[str]] = {}
    for r in rows:
        groups.setdefault((r["session_id"], r["normalized_query"]), []).append(r["created_at"])
    loops: list[dict[str, Any]] = []
    for (session_id, query), stamps in sorted(groups.items()):
        ms = [_epoch_ms(s) for s in stamps]
        best_i, best_n = 0, 0
        for i in range(len(ms)):
            n = sum(1 for j in range(i, len(ms)) if ms[j] - ms[i] <= window_ms)
            if n > best_n:
                best_i, best_n = i, n
        if best_n >= loop_threshold:
            last_i = max(j for j in range(best_i, len(ms)) if ms[j] - ms[best_i] <= window_ms)
            loops.append(
                {
                    "session_id": session_id,
                    "query": query,
                    "count": best_n,
                    "first_at": stamps[best_i],
                    "last_at": stamps[last_i],
                }
            )

    return {
        "since": cutoff,
        "totals": {
            "calls": total_calls,
            "errors": total_errors,
            "error_ratio": ratio(total_errors, total_calls),
        },
        "tools": tools,
        "quota": quota,
        "loops": loops,
        "loop_detection": {"threshold": loop_threshold, "window": loop_window},
    }


def render(stats: dict[str, Any]) -> str:
    return json.dumps(stats, indent=2, sort_keys=True, ensure_ascii=False)
