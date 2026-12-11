# lionsearch-mcp (Python)

MCP server (stdio) for Brave Search with a local SQLite store, an audit log and a `stats` command.
Interchangeable with the TypeScript build ([`@rendord/lionsearch-mcp`](https://www.npmjs.com/package/@rendord/lionsearch-mcp)):
same six tools, same output, same database file.

```bash
BRAVE_SEARCH_API_KEY=... uvx lionsearch-mcp          # serve on stdio
uvx lionsearch-mcp stats --since 24h                 # usage, latency, quota, loop detection
```

Tools: `search`, `search_news`, `get_html`, `get_search`, `list_searches`, `list_sessions`.
Configuration for Pi and Claude Code (plain `env` and macOS Keychain), the tool reference and
security notes are in the [project README](https://github.com/rendord/lionsearch#readme). MIT licensed.
