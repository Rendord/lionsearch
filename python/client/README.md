# lionsearch (Python)

Typed async Brave Search client: web search, news search and URL fetch-to-text. Responses are
mapped into the `lionsearch.v1` protobuf messages shared with the TypeScript client
([`@rendord/lionsearch`](https://www.npmjs.com/package/@rendord/lionsearch)).

```python
import asyncio
from lionsearch import LionSearch


async def main() -> None:
    async with LionSearch() as brave:  # BRAVE_SEARCH_API_KEY, or LionSearch("key")
        res = await brave.search("rust ownership", lang="en", region="US", count=5)
        for r in res.value.results:
            print(r.title, r.url, r.snippet)
        news = await brave.search_news("mars", freshness="pw")
        page = await brave.fetch_text("https://example.com", max_chars=5000)
        print(page.value.text, res.meta.rate_limit)


asyncio.run(main())
```

Errors are `LionSearchError` with `.kind` in `rate_limited`, `upstream_error`, `timeout`,
`invalid_args`, `fetch_blocked`. The API key is never included in `repr`, exceptions or logs, and
`fetch_text` only reaches public http(s) addresses.

See the [project README](https://github.com/rendord/lionsearch#readme) for the MCP server, the
tool reference and security notes. MIT licensed.
