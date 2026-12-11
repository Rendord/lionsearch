# Design decisions

Format: **decision**, alternatives considered, reason. Items marked *(deviation)* differ from, or
fill a gap in, the original brief.

## Data and schema

### Proto uses no floats and no 64-bit integers
- Alternatives: `int64` timestamps, `double` scores.
- Reason: proto3 JSON renders `int64` as a string and floats vary in formatting across runtimes.
  Avoiding both makes canonical JSON byte-identical between Python and TypeScript. Ages and
  timestamps stay as the strings Brave gives us.

### One `SearchResult` message for web and news
- Alternatives: `WebResult` and `NewsResult` messages.
- Reason: the compact view and `get_search` output are identical for both kinds; fields that only
  exist for one kind (`extra_snippets`, `source`, `breaking`) are simply unset on the other.
  `SearchKind` on the response says which it is.

### Canonical JSON = proto3 JSON, lowerCamelCase, sorted keys, compact, UTF-8
- Alternatives: proto binary in SQLite; snake_case field names.
- Reason: readable in `sqlite3`, diffable in conformance fixtures, trivially readable by both
  languages. Optional strings are set only when Brave sends a non-empty value, so "absent" is the
  only way to say "empty" and both runtimes agree on presence.

### Mapping rules for Brave JSON
- Snippets/titles: tags stripped, then a fixed set of entities decoded (`&amp; &lt; &gt; &quot;
  &apos; &nbsp;` plus decimal/hex numeric references), whitespace collapsed. Other named entities
  are left as is. Reason: identical behaviour in both languages without shipping an entity table;
  Brave only emits the common ones.
- Results without a `url` are dropped. `altered_query` is set only if it differs from the original.
- `source` (news) is taken from Brave's `source` field only; nothing is guessed from other fields.
- A `breaking` value that is not a boolean is dropped.

### Generated code is committed
- Alternatives: generate at build/CI time only.
- Reason: `pip install` / `npm install` from a git checkout and IDEs work without `protoc`;
  `make codegen-check` (run in CI) fails when the committed output is stale.
- `protoc` comes from the pinned `grpcio-tools` dev dependency (`uv run python -m grpc_tools.protoc`)
  rather than a system install, so output is reproducible on any machine (the brief's Homebrew
  `protoc` was 36.x, whose gencode would force `protobuf>=7.36` on every user). Gencode from protoc
  6.31 works with runtimes 6.31 to 7.x (both verified), hence `protobuf>=6.31,<8`. TypeScript uses
  `protoc-gen-es` (npm) driven by the same protoc.

### The SQL schema and tool definitions are embedded as generated source
- Alternatives: ship `sqlite.sql` as package data; read it from the repo at runtime.
- Reason: wheels and npm tarballs cannot reach a file outside the package. `scripts/embed_schema.py`
  turns `schema/sqlite.sql` and `schema/tools.json` into `_schema.py`/`_tools.py` and
  `schema.ts`/`tools-def.ts`, checked by `codegen-check`. Tests assert both servers advertise
  tool schemas equal to `schema/tools.json`.

### Timestamps are UTC ISO-8601 with milliseconds (`...789Z`) stored as text
- Reason: sorts lexicographically, identical in both languages, human readable.

## Tools

### Tool output is JSON text; no `structuredContent`
- Reason: a single text block with sorted-key compact JSON is identical across SDKs and easy to
  compare in the cross-language test.

### `get_search` also accepts a `fetch_id` *(gap-fill)*
- The brief gives `get_search(search_id)` and says `get_html` stores pages under a `fetch_id`, but
  has no way to read a stored page back. The id prefix (`srch_` / `fetch_`) disambiguates; the
  parameter keeps the name `search_id`. Retrieved page text is wrapped in the untrusted markers
  again.

### Extra fields beyond the brief
- `search`/`search_news` also return `session_id`, `kind`, `result_count`, `more_results_available`
  and `altered_query` (when Brave spell-corrected). `list_sessions` returns `fetch_count` and
  `current`. `list_searches` caps `limit` at 200 (default 20).

### Argument validation lives in the app, not the MCP SDK
- The SDKs' built-in schema validation produces free-text errors with no `kind`. Both servers turn
  validation off and validate themselves, so every failure is `invalid_args` in the same JSON
  shape. The advertised `inputSchema` is unchanged.

### Unexpected exceptions map to `upstream_error`
- The brief fixes five error kinds and none means "internal bug". The message says
  `unexpected server error: <ExceptionName>` and the (redacted) trace goes to the log.

### No retries or backoff in the clients
- Reason: the caller (an LLM) can read `rate_limited` plus the reset hint and decide. Hidden retries
  would also blur the latency numbers in `stats`.

## Servers

### Python: official `mcp` 1.x, low-level `Server`; pinned `<2`
- Alternatives: `FastMCP` decorators; mcp 2.x (current at build time).
- Reason: the low-level API lets us return exact `CallToolResult`s with `isError` and shared
  schemas. 2.x is a new major with a different surface; widen the pin after testing it.

### TypeScript: low-level `Server` from `@modelcontextprotocol/sdk` 1.x
- Same reasoning; `McpServer.registerTool` would force zod schemas that duplicate `tools.json`.

### TypeScript uses `node:sqlite`; Node >= 22.13 *(deviation: brief suggested Node >= 20)*
- Alternatives: `better-sqlite3` (native addon, needs a prebuilt binary or a toolchain, install
  scripts); `sql.js`.
- Reason: zero native dependencies means `npx` just works. Node 20 is end-of-life. On Node 22 the
  module prints an experimental warning to stderr (harmless; stdout stays clean).

### Both servers write SQLite in WAL mode with a 5 s busy timeout
- Reason: two servers (or a server and `stats`) may share one file. Tested via the
  cross-language suite. `stats` opens the database read-only.

### Sessions are one per process; `session_id` is generated at startup and written as a row
- IDs are `<prefix>_<12 hex>` (`sess_`, `call_`, `srch_`, `fetch_`).

### Database location and permissions
- Default is the platform user-data directory (implemented by hand in both languages to avoid a
  dependency); `LIONSEARCH_DB_PATH` overrides. Directory `0700`, file `0600`. No eviction.

### `.env` loading is built in, for development
- A tiny loader reads `.env` from the working directory; real environment variables win. It is not
  a dependency and handles only `KEY=VALUE`, `export`, quotes and comments.

### `.env.example` is committed as `env.example`
- The tooling used to build this repo refuses to write any file named `.env*`. FINALIZE.md has the
  one-line `git mv` that restores the conventional name; the README refers to `.env.example`.

## Security

### Secrets
- The key is held in a `_Secret` (Python) / `#private` class (TypeScript) whose `repr`, `str`, JSON
  and `util.inspect` output is `<secret>`; pickling is refused. A `Redactor` scrubs the exact key
  value and `X-Subscription-Token` header values. Every string written to SQLite and every log
  line passes through it, including user-supplied text (queries, URLs), so a key pasted into a
  query is also scrubbed. Tests cover logs, DB bytes (including the WAL), exceptions and reprs.

### SSRF defence for `get_html` is in the client, not the server
- The clients' fetch-to-text feature is public API, so safety is on by default there.
- Python: resolve, check every address, then connect to the validated IP with the original `Host`
  header and TLS SNI (httpx `sni_hostname`), so a second DNS answer cannot redirect the request.
- TypeScript: validation happens inside the socket `lookup` hook of `node:http(s)`, i.e. on the
  address actually connected to. Literal IPs are checked up front.
- Both: redirects followed manually (max 5) and re-validated; `trust_env=False` / no `fetch()` so
  ambient proxies cannot bypass the check; embedded credentials rejected; response size counted
  after decompression (a gzip bomb hits the cap); only `text/*` and `application/xhtml+xml`.
- Residual risk: an HTTP(S) proxy-based network (egress through a proxy that resolves names itself)
  is not supported for fetches; page text can still contain prompt-injection attempts.

### Over-size responses are rejected, not truncated
- `fetch_blocked: response is larger than N bytes` (default 5 MiB). Predictable beats surprising
  partial content; `max_chars` is the knob for output size.

### Charset handling
- Charset comes from the `Content-Type` header only (default UTF-8, invalid bytes replaced). HTML
  `<meta charset>` is not sniffed.

### Test-only environment hooks
- `LIONSEARCH_BRAVE_BASE_URL` and `LIONSEARCH_UNSAFE_ALLOW_PRIVATE_NETWORKS=1` exist so the stdio
  end-to-end tests can point at a local fake. The second logs a warning at startup. They are
  documented as not for production because the first would send the key to wherever it points.

## Observability

### Log format
- One JSON object per line on stderr with `ts`, `level`, `session_id`, `call_id`, `tool`, `event`,
  `duration_ms` plus event-specific fields. Events: `session_start`, `server_ready`, `tool_start`
  (debug), `tool_call`, `tool_exception`, `audit_write_failed`, `session_end`.
- No OpenTelemetry (per brief).

### `stats` output
- JSON, identical from both servers. `error_ratio` is a fixed 4-decimal *string* computed with
  integer arithmetic (half-up) because JSON number formatting and `toFixed`/`format` rounding
  differ between languages. Percentiles are nearest-rank over `upstream_ms` (calls without an
  upstream request are excluded). Quota reads the newest audit row that carries rate-limit
  headers. Loop detection groups `searches` by (session, normalised query) and reports the densest
  window of at least `--loop-threshold` (default 3) searches within `--loop-window` (default 10m).
- Normalisation: lower-case, collapse whitespace, trim. Language-specific lower-casing could in
  theory differ for exotic characters; this only affects loop grouping.

## Tooling

- Python: uv workspace, ruff (lint + format), mypy strict, pytest (+ pytest-asyncio), httpx.
- TypeScript: npm workspaces, strict tsconfig with `noUncheckedIndexedAccess`, vitest, ESLint
  (typescript-eslint), TypeScript 5.9 (TypeScript 7 was available but is a new toolchain).
- Python test directories are named `client_tests` / `mcp_tests` (not `tests`) so the two packages
  can coexist in one pytest/mypy run without module-name collisions; cross-language tests live in
  root `tests/`.
- Lockfiles (`uv.lock`, `package-lock.json`) reference the public registries.
- Python supports >= 3.10; `httpx[socks]` is a dependency so environments with a SOCKS proxy
  variable set do not crash at client construction.
