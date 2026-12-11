import { chmodSync, mkdirSync } from "node:fs";
import { dirname } from "node:path";
import { DatabaseSync } from "node:sqlite";
import type { Redactor } from "@rendord/lionsearch";
import { SCHEMA_SQL } from "./schema.js";

export type Row = Record<string, string | number | null>;
type Params = Record<string, string | number | null>;

export function connect(path: string, opts: { readOnly?: boolean } = {}): DatabaseSync {
  let db: DatabaseSync;
  if (opts.readOnly) {
    db = new DatabaseSync(path, { readOnly: true });
  } else {
    mkdirSync(dirname(path), { recursive: true, mode: 0o700 });
    db = new DatabaseSync(path);
    db.exec("PRAGMA journal_mode=WAL");
    db.exec("PRAGMA synchronous=NORMAL");
    db.exec(SCHEMA_SQL);
    try {
      chmodSync(path, 0o600);
    } catch {
      /* best effort */
    }
  }
  db.exec("PRAGMA busy_timeout=5000");
  db.exec("PRAGMA foreign_keys=ON");
  return db;
}

const likeEscape = (t: string) => t.replace(/\\/g, "\\\\").replace(/%/g, "\\%").replace(/_/g, "\\_");

/** SQLite store. Every string written passes through the redactor first. */
export class Store {
  constructor(
    readonly db: DatabaseSync,
    private readonly redactor?: Redactor,
  ) {}

  close(): void {
    this.db.close();
  }

  #clean(row: Params): Params {
    if (!this.redactor) return row;
    const out: Params = {};
    for (const [k, v] of Object.entries(row)) out[k] = typeof v === "string" ? this.redactor.redact(v) : v;
    return out;
  }

  addSession(sessionId: string, startedAt: string, server: string, version: string): void {
    this.db
      .prepare("INSERT INTO sessions(session_id, started_at, server, version) VALUES (?,?,?,?)")
      .run(sessionId, startedAt, server, version);
  }

  addSearch(row: Params): void {
    this.db
      .prepare(
        "INSERT INTO searches(search_id, session_id, call_id, kind, query, normalized_query, lang, region," +
          " freshness, created_at, result_count, response_json) VALUES (:search_id,:session_id,:call_id," +
          ":kind,:query,:normalized_query,:lang,:region,:freshness,:created_at,:result_count,:response_json)",
      )
      .run(this.#clean(row));
  }

  addFetch(row: Params): void {
    this.db
      .prepare(
        "INSERT INTO fetches(fetch_id, session_id, call_id, url, created_at, response_json)" +
          " VALUES (:fetch_id,:session_id,:call_id,:url,:created_at,:response_json)",
      )
      .run(this.#clean(row));
  }

  addToolCall(row: Params): void {
    this.db
      .prepare(
        "INSERT INTO tool_calls(call_id, session_id, tool, args_json, started_at, duration_ms, upstream_ms," +
          " is_error, error_kind, response_chars, rl_limit, rl_remaining, rl_reset, rl_policy) VALUES" +
          " (:call_id,:session_id,:tool,:args_json,:started_at,:duration_ms,:upstream_ms,:is_error," +
          ":error_kind,:response_chars,:rl_limit,:rl_remaining,:rl_reset,:rl_policy)",
      )
      .run(this.#clean(row));
  }

  getSearch(id: string): Row | undefined {
    return this.db.prepare("SELECT * FROM searches WHERE search_id = ?").get(id) as Row | undefined;
  }

  getFetch(id: string): Row | undefined {
    return this.db.prepare("SELECT * FROM fetches WHERE fetch_id = ?").get(id) as Row | undefined;
  }

  listSearches(queryContains: string | null, sessionId: string | null, since: string | null, limit: number): Row[] {
    const where: string[] = [];
    const args: (string | number)[] = [];
    if (queryContains) {
      where.push("lower(query) LIKE ? ESCAPE '\\'");
      args.push(`%${likeEscape(queryContains.toLowerCase())}%`);
    }
    if (sessionId) {
      where.push("session_id = ?");
      args.push(sessionId);
    }
    if (since) {
      where.push("created_at >= ?");
      args.push(since);
    }
    let sql = "SELECT * FROM searches";
    if (where.length) sql += " WHERE " + where.join(" AND ");
    sql += " ORDER BY created_at DESC, rowid DESC LIMIT ?";
    args.push(limit);
    return this.db.prepare(sql).all(...args) as Row[];
  }

  listSessions(limit: number): Row[] {
    return this.db
      .prepare(
        "SELECT s.session_id, s.started_at, s.server, s.version," +
          " (SELECT COUNT(*) FROM searches x WHERE x.session_id = s.session_id) AS search_count," +
          " (SELECT COUNT(*) FROM fetches f WHERE f.session_id = s.session_id) AS fetch_count" +
          " FROM sessions s ORDER BY s.started_at DESC, s.rowid DESC LIMIT ?",
      )
      .all(limit) as Row[];
  }
}
