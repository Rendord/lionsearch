# @rendord/lionsearch

Typed Brave Search client for Node (>= 22.13): web search, news search and URL fetch-to-text.
Responses are mapped into the `lionsearch.v1` protobuf messages shared with the Python client
([`lionsearch`](https://pypi.org/project/lionsearch/)).

```ts
import { LionSearch } from "@rendord/lionsearch";

const brave = new LionSearch(); // BRAVE_SEARCH_API_KEY, or new LionSearch({ apiKey })
const res = await brave.search("rust ownership", { lang: "en", region: "US", count: 5 });
for (const r of res.value.results) console.log(r.title, r.url, r.snippet);
const news = await brave.searchNews("mars", { freshness: "pw" });
const page = await brave.fetchText("https://example.com", { maxChars: 5000 });
console.log(page.value.text, res.meta.rateLimit);
```

Errors are `LionSearchError` with `.kind` in `rate_limited`, `upstream_error`, `timeout`,
`invalid_args`, `fetch_blocked`. The API key never appears in `toString`, JSON, `util.inspect`,
exceptions or logs, and `fetchText` only reaches public http(s) addresses.

See the [project README](https://github.com/rendord/lionsearch#readme) for the MCP server, the
tool reference and security notes. MIT licensed.
