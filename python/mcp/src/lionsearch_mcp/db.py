"""SQLite store shared (by schema) with the TypeScript server."""

from __future__ import annotations

import contextlib
import sqlite3
from pathlib import Path
from typing import Any

from lionsearch import Redactor

from lionsearch_mcp._schema import SCHEMA_SQL


def connect(path: Path | str, *, read_only: bool = False) -> sqlite3.Connection:
    p = Path(path)
    if read_only:
        conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5.0)
    else:
        p.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        conn = sqlite3.connect(p, timeout=5.0)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.executescript(SCHEMA_SQL)
        with contextlib.suppress(OSError):
            p.chmod(0o600)
    conn.execute("PRAGMA busy_timeout=5000")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.row_factory = sqlite3.Row
    return conn


def _like_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class Store:
    """Every string written is passed through the redactor first."""

    def __init__(self, conn: sqlite3.Connection, redactor: Redactor | None = None) -> None:
        self.conn = conn
        self._redactor = redactor

    def _clean(self, row: dict[str, Any]) -> dict[str, Any]:
        if self._redactor is None:
            return row
        return {k: self._redactor.redact(v) if isinstance(v, str) else v for k, v in row.items()}

    def close(self) -> None:
        self.conn.close()

    def add_session(self, session_id: str, started_at: str, server: str, version: str) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO sessions(session_id, started_at, server, version) VALUES (?,?,?,?)",
                (session_id, started_at, server, version),
            )

    def add_search(self, row: dict[str, Any]) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO searches(search_id, session_id, call_id, kind, query,"
                " normalized_query, lang, region, freshness, created_at, result_count, response_json)"
                " VALUES (:search_id,:session_id,:call_id,:kind,:query,:normalized_query,"
                ":lang,:region,:freshness,:created_at,:result_count,:response_json)",
                self._clean(row),
            )

    def add_fetch(self, row: dict[str, Any]) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO fetches(fetch_id, session_id, call_id, url, created_at, response_json)"
                " VALUES (:fetch_id,:session_id,:call_id,:url,:created_at,:response_json)",
                self._clean(row),
            )

    def add_tool_call(self, row: dict[str, Any]) -> None:
        with self.conn:
            self.conn.execute(
                "INSERT INTO tool_calls(call_id, session_id, tool, args_json, started_at,"
                " duration_ms, upstream_ms, is_error, error_kind, response_chars, rl_limit, rl_remaining,"
                " rl_reset, rl_policy) VALUES (:call_id,:session_id,:tool,:args_json,:started_at,"
                ":duration_ms,:upstream_ms,:is_error,:error_kind,:response_chars,:rl_limit,"
                ":rl_remaining,:rl_reset,:rl_policy)",
                self._clean(row),
            )

    def get_search(self, search_id: str) -> sqlite3.Row | None:
        cur = self.conn.execute("SELECT * FROM searches WHERE search_id = ?", (search_id,))
        row: sqlite3.Row | None = cur.fetchone()
        return row

    def get_fetch(self, fetch_id: str) -> sqlite3.Row | None:
        cur = self.conn.execute("SELECT * FROM fetches WHERE fetch_id = ?", (fetch_id,))
        row: sqlite3.Row | None = cur.fetchone()
        return row

    def list_searches(
        self, query_contains: str | None, session_id: str | None, since: str | None, limit: int
    ) -> list[sqlite3.Row]:
        where, args = [], []
        if query_contains:
            where.append("lower(query) LIKE ? ESCAPE '\\'")
            args.append(f"%{_like_escape(query_contains.lower())}%")
        if session_id:
            where.append("session_id = ?")
            args.append(session_id)
        if since:
            where.append("created_at >= ?")
            args.append(since)
        sql = "SELECT * FROM searches"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?"
        args.append(str(limit))
        return self.conn.execute(sql, args).fetchall()

    def list_sessions(self, limit: int) -> list[sqlite3.Row]:
        return self.conn.execute(
            "SELECT s.session_id, s.started_at, s.server, s.version,"
            " (SELECT COUNT(*) FROM searches x WHERE x.session_id = s.session_id) AS search_count,"
            " (SELECT COUNT(*) FROM fetches f WHERE f.session_id = s.session_id) AS fetch_count"
            " FROM sessions s ORDER BY s.started_at DESC, s.rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()
