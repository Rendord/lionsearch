# @rendord/lionsearch-mcp

MCP server (stdio) for Brave Search with a local SQLite store, an audit log and a `stats` command.
Requires Node >= 22.13. Interchangeable with the Python build
([`lionsearch-mcp`](https://pypi.org/project/lionsearch-mcp/)): same six tools, same output, same
database file.

```bash
BRAVE_SEARCH_API_KEY=... npx -y @rendord/lionsearch-mcp          # serve on stdio
npx -y @rendord/lionsearch-mcp stats --since 24h                 # usage, latency, quota, loops
```

Tools: `search`, `search_news`, `get_html`, `get_search`, `list_searches`, `list_sessions`.
Configuration for Pi and Claude Code (plain `env` and macOS Keychain), the tool reference and
security notes are in the [project README](https://github.com/rendord/lionsearch#readme). MIT licensed.
