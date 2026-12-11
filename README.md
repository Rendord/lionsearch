# lionsearch

Brave Search for agents, as a small stack you can read in an afternoon: a protobuf
schema, twin **Python** and **TypeScript** clients, and twin **MCP servers** that
store every result and an audit log in SQLite.

- Search the web and news, fetch a page as plain text.
- Every search and page fetch is stored and can be recalled later by id.
- Every tool call is audited (latency, errors, Brave quota) and summarised by `lionsearch-mcp stats`.
- The Python and TypeScript implementations are interchangeable: same tools, same output, same database.

| Package | Registry | What it is |
|---|---|---|
| `lionsearch` | PyPI | Python client: Brave JSON → proto messages |
| `lionsearch-mcp` | PyPI | Python MCP server, SQLite store, `stats` |
| `@rendord/lionsearch` | npm | TypeScript client |
| `@rendord/lionsearch-mcp` | npm | TypeScript MCP server, SQLite store, `stats` |

## Architecture

```
                     Brave Search API (JSON over HTTPS)
                                  │
              ┌───────────────────┴───────────────────┐
              ▼                                       ▼
   python/client  (lionsearch)           typescript/client  (@rendord/lionsearch)
   Brave JSON ─► lionsearch.v1 proto     Brave JSON ─► lionsearch.v1 proto
              ▲            ▲                          ▲            ▲
              │            └──── proto/ (source of truth) ─────────┘
              │                 conformance/ (shared fixtures, both must pass)
              │
   python/mcp  (lionsearch-mcp)          typescript/mcp  (@rendord/lionsearch-mcp)
   6 MCP tools · stdio · stats           6 MCP tools · stdio · stats
              │                                       │
              └────────────► schema/sqlite.sql ◄──────┘
                          one SQLite file, readable by either
                                  │
                       MCP client (Pi, Claude Code, …)
```

- **Proto is internal.** Brave's JSON is mapped into `lionsearch.v1` messages at the client
  boundary (an anti-corruption layer). Nothing downstream sees raw Brave payloads, and unexpected
  shapes are dropped, not crashed on.
- **Clients know nothing about MCP or SQLite.** They do web search, news search and URL fetch-to-text.
- **Conformance.** `conformance/` holds pairs of raw Brave JSON and the expected canonical proto
  JSON (plus HTML → text pairs). Both clients must reproduce them byte for byte.
- **Servers share a database.** Results are stored as canonical proto JSON using `schema/sqlite.sql`.
  A test has one server read the database written by the other.

```
lionsearch/
  proto/            .proto files, the single source of truth for data types
  python/client/    PyPI: lionsearch
  python/mcp/       PyPI: lionsearch-mcp
  typescript/client/ npm: @rendord/lionsearch
  typescript/mcp/   npm: @rendord/lionsearch-mcp
  conformance/      shared fixtures
  schema/           sqlite.sql and tools.json (shared by both servers)
  scripts/          codegen, with-keychain-key
  docs/decisions.md design decisions and deviations
```

## Install

You need a [Brave Search API](https://brave.com/search/api/) key.

```bash
# Python (3.10+)
uvx lionsearch-mcp            # run the server without installing
pip install lionsearch        # client only
pip install lionsearch-mcp    # server

# TypeScript (Node 22.13+)
npx -y @rendord/lionsearch-mcp
npm install @rendord/lionsearch   # client only
```

### Client usage

```python
import asyncio
from lionsearch import LionSearch, to_canonical_json

async def main() -> None:
    async with LionSearch() as brave:                      # key from BRAVE_SEARCH_API_KEY
        res = await brave.search("rust ownership", lang="en", region="US", count=5)
        for r in res.value.results:
            print(r.title, r.url)
        print(res.meta.rate_limit)                         # Brave quota headers
        print(to_canonical_json(res.value))

asyncio.run(main())
```

```ts
import { LionSearch, SearchResponseSchema, toCanonicalJson } from "@rendord/lionsearch";

const brave = new LionSearch();                            // key from BRAVE_SEARCH_API_KEY
const res = await brave.search("rust ownership", { lang: "en", region: "US", count: 5 });
for (const r of res.value.results) console.log(r.title, r.url);
console.log(toCanonicalJson(SearchResponseSchema, res.value));
```

Also: `search_news(q, lang, region, count, freshness)` / `searchNews(...)` and
`fetch_text(url, max_chars)` / `fetchText(url, { maxChars })`. Failures raise `LionSearchError`
with a `kind` of `rate_limited`, `upstream_error`, `timeout`, `invalid_args` or `fetch_blocked`.

## Configure the MCP server

The server reads `BRAVE_SEARCH_API_KEY` from its environment and exits with a message on stderr if
it is missing. Pick one of the two setups below.

### 1. Plain `env` block

Simple, but the key sits in a config file in plain text. Keep that file private (user-level, not
committed).

**Pi** (`~/.pi/agent/mcp.json`; or `pi mcp add lionsearch --env BRAVE_SEARCH_API_KEY='${BRAVE_SEARCH_API_KEY}' -- uvx lionsearch-mcp`):

```json
{
  "mcpServers": {
    "lionsearch": {
      "command": "uvx",
      "args": ["lionsearch-mcp"],
      "env": { "BRAVE_SEARCH_API_KEY": "BSA..." }
    }
  }
}
```

**Claude Code** (`claude mcp add lionsearch -e BRAVE_SEARCH_API_KEY=BSA... -- uvx lionsearch-mcp`, or `~/.claude.json` / `.mcp.json`):

```json
{
  "mcpServers": {
    "lionsearch": {
      "command": "uvx",
      "args": ["lionsearch-mcp"],
      "env": { "BRAVE_SEARCH_API_KEY": "BSA..." }
    }
  }
}
```

For the TypeScript server use `"command": "npx", "args": ["-y", "@rendord/lionsearch-mcp"]`.

### 2. macOS Keychain wrapper (recommended)

The key lives only in the Keychain. `scripts/with-keychain-key` reads it, exports it and `exec`s
the real server.

```bash
# one-time: store the key (prompts without echoing it)
security add-generic-password -s lionsearch-brave-api-key -a "$USER" -w
```

Copy `scripts/with-keychain-key` somewhere stable (or point at your checkout):

**Pi**

```json
{
  "mcpServers": {
    "lionsearch": {
      "command": "/path/to/lionsearch/scripts/with-keychain-key",
      "args": ["--", "uvx", "lionsearch-mcp"]
    }
  }
}
```

Pi can also run a command to fill a value, without the wrapper:

```json
{
  "mcpServers": {
    "lionsearch": {
      "command": "uvx",
      "args": ["lionsearch-mcp"],
      "env": { "BRAVE_SEARCH_API_KEY": "!security find-generic-password -s lionsearch-brave-api-key -w" }
    }
  }
}
```

**Claude Code**

```bash
claude mcp add lionsearch -- /path/to/lionsearch/scripts/with-keychain-key -- uvx lionsearch-mcp
```

```json
{
  "mcpServers": {
    "lionsearch": {
      "command": "/path/to/lionsearch/scripts/with-keychain-key",
      "args": ["--", "npx", "-y", "@rendord/lionsearch-mcp"]
    }
  }
}
```

Options: `-s SERVICE` / `-a ACCOUNT` (or `LIONSEARCH_KEYCHAIN_SERVICE` / `LIONSEARCH_KEYCHAIN_ACCOUNT`).

### Other settings

| Variable | Meaning |
|---|---|
| `BRAVE_SEARCH_API_KEY` | Required. Never logged or stored. |
| `LIONSEARCH_DB_PATH` | SQLite file. Default: the platform user-data dir (`~/Library/Application Support/lionsearch/`, `$XDG_DATA_HOME` or `~/.local/share/lionsearch/`, `%LOCALAPPDATA%\lionsearch\`). |
| `LIONSEARCH_LOG_LEVEL` | `debug`, `info` (default), `warn`, `error`. Logs are JSON lines on stderr. |

For development, a `.env` in the working directory is loaded (the real environment wins). Copy
`.env.example` to `.env`; `.env` is gitignored.

## Tools

Both servers expose the same six tools with identical parameters and output (compact JSON text).
A *session* is one server process; every stored row and log line carries its `session_id`.

| Tool | Parameters | Behaviour |
|---|---|---|
| `search` | `q`, `lang?`, `region?`, `count?` (1–20) | Web search. Returns compact results (`title`, `url`, `snippet`, `age`) and a `search_id`. The full proto result is stored. |
| `search_news` | `q`, `lang?`, `region?`, `count?` (1–50), `freshness?` (`pd`/`pw`/`pm`/`py`/`YYYY-MM-DDtoYYYY-MM-DD`) | News search, same shape. |
| `get_html` | `url`, `max_chars?` (default 20000) | Fetches a page and returns extracted text plus a `fetch_id`. Stored. Text is wrapped in `<untrusted_web_content>` markers. |
| `get_search` | `search_id` (or a `fetch_id`) | The full stored result, including fields left out of the compact view (extra snippets, page age, thumbnail, …). |
| `list_searches` | `query_contains?`, `session_id?`, `since?`, `limit?` | Past searches, newest first: id, query, kind, timestamp, result count. `since` is ISO-8601 or a duration such as `24h`, `7d`. |
| `list_sessions` | `limit?` | Past sessions with search and fetch counts. |

Failures are normal tool results with `isError: true` and a body like
`{"error": {"kind": "rate_limited", "message": "…"}}`. Kinds: `rate_limited`, `upstream_error`,
`timeout`, `invalid_args`, `fetch_blocked`. The server never crashes on upstream failures.

## Stats

```bash
lionsearch-mcp stats                       # everything in the database
lionsearch-mcp stats --since 24h           # last 24 hours (30m, 7d, … or an ISO-8601 time)
lionsearch-mcp stats --loop-threshold 5 --loop-window 2m
lionsearch-mcp stats --db /path/to/lionsearch.sqlite
```

Prints JSON (identical from the Python and TypeScript builds):

- `totals` and per-`tools` call count, error count and `error_ratio` (a 4-decimal string);
- `upstream_p50_ms` / `upstream_p95_ms` per tool (nearest-rank);
- `quota`: the most recent Brave rate-limit headers and the remaining monthly quota;
- `loops`: sessions that repeated the same normalised query N or more times within a short
  window (default 3 times in 10 minutes), a sign an agent is stuck.

## Security notes

- **The API key** is read from the environment, wrapped in a secret type (no `repr`/`toString`),
  and only ever sent to Brave. A redaction filter scrubs the key and `X-Subscription-Token`
  values from stderr, SQLite and error messages. Page fetches use a separate HTTP client that
  carries no credentials.
- **`get_html` is hardened against SSRF.** Only `http`/`https`; no embedded credentials; private,
  loopback, link-local, CGNAT, multicast and other non-public addresses are refused, checked
  again on every redirect (max 5) and against the address actually connected to (anti DNS
  rebinding). Ambient proxy settings are ignored for fetches. Responses are capped in time and
  size, and only `text/*` content is read.
- **Fetched text is untrusted.** It is wrapped in `<untrusted_web_content source="…">` markers and
  the closing marker is neutralised inside the body. Treat anything inside as data, not
  instructions. This reduces, but does not eliminate, prompt-injection risk.
- **The database** is created owner-only (`0600`, directory `0700`) and keeps everything the server
  has seen: queries, results and page text. There is no eviction; delete the file to start over.
- **stdout is reserved for the protocol.** Logs, warnings and stray prints go to stderr.
- Two test-only variables exist, `LIONSEARCH_BRAVE_BASE_URL` and
  `LIONSEARCH_UNSAFE_ALLOW_PRIVATE_NETWORKS=1`. Do not set them in a real configuration.

## Development

```bash
make bootstrap     # uv sync + npm install
make codegen       # regenerate proto bindings and embedded schema
make check         # lint + type-check, both languages
make test          # unit, conformance, stdio end-to-end, cross-language
make conformance   # just the shared fixtures, both clients
```

Tests never call the live Brave API. Each client has one opt-in live smoke test that is skipped
unless `BRAVE_SEARCH_API_KEY` is set (`uv run pytest python/client/client_tests/test_live.py`,
`npx vitest run --root typescript/client`).

Design decisions and deviations from the original brief are in [docs/decisions.md](docs/decisions.md).

## Acknowledgements

The TypeScript server's shape follows common MCP starter layouts; the
MCP-Server-Starter by Seth Rose (MIT) was a
reference for stdio/stderr and shutdown conventions.

## License

MIT © rendord
