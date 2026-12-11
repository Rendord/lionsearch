// GENERATED from schema/sqlite.sql by scripts/embed_schema.py. Do not edit.

export const SCHEMA_SQL = `-- lionsearch shared SQLite schema. Both MCP servers apply this file verbatim.
-- Result payloads are canonical proto3 JSON (lowerCamelCase) in *_json columns.
-- Timestamps are UTC ISO-8601 with milliseconds: 2026-01-31T12:34:56.789Z.

CREATE TABLE IF NOT EXISTS sessions (
  session_id  TEXT PRIMARY KEY,
  started_at  TEXT NOT NULL,
  server      TEXT NOT NULL,           -- 'python' | 'typescript'
  version     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS searches (
  search_id         TEXT PRIMARY KEY,
  session_id        TEXT NOT NULL REFERENCES sessions(session_id),
  call_id           TEXT NOT NULL,
  kind              TEXT NOT NULL,     -- 'web' | 'news'
  query             TEXT NOT NULL,
  normalized_query  TEXT NOT NULL,
  lang              TEXT,
  region            TEXT,
  freshness         TEXT,
  created_at        TEXT NOT NULL,
  result_count      INTEGER NOT NULL,
  response_json     TEXT NOT NULL      -- lionsearch.v1.SearchResponse
);
CREATE INDEX IF NOT EXISTS idx_searches_session ON searches(session_id, created_at);
CREATE INDEX IF NOT EXISTS idx_searches_created ON searches(created_at);
CREATE INDEX IF NOT EXISTS idx_searches_normalized ON searches(normalized_query);

CREATE TABLE IF NOT EXISTS fetches (
  fetch_id      TEXT PRIMARY KEY,
  session_id    TEXT NOT NULL REFERENCES sessions(session_id),
  call_id       TEXT NOT NULL,
  url           TEXT NOT NULL,
  created_at    TEXT NOT NULL,
  response_json TEXT NOT NULL          -- lionsearch.v1.FetchResult
);
CREATE INDEX IF NOT EXISTS idx_fetches_session ON fetches(session_id, created_at);

CREATE TABLE IF NOT EXISTS tool_calls (
  call_id         TEXT PRIMARY KEY,
  session_id      TEXT NOT NULL REFERENCES sessions(session_id),
  tool            TEXT NOT NULL,
  args_json       TEXT NOT NULL,       -- redacted
  started_at      TEXT NOT NULL,
  duration_ms     INTEGER NOT NULL,
  upstream_ms     INTEGER,             -- NULL when no upstream request was made
  is_error        INTEGER NOT NULL,    -- 0 | 1
  error_kind      TEXT,
  response_chars  INTEGER NOT NULL,
  rl_limit        TEXT,
  rl_remaining    TEXT,
  rl_reset        TEXT,
  rl_policy       TEXT
);
CREATE INDEX IF NOT EXISTS idx_tool_calls_started ON tool_calls(started_at);
CREATE INDEX IF NOT EXISTS idx_tool_calls_session ON tool_calls(session_id);
`;
