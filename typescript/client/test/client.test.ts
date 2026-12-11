import { inspect } from "node:util";
import { describe, expect, it } from "vitest";
import {
  LionSearch,
  LionSearchError,
  SearchKind,
  SearchResponseSchema,
  fromCanonicalJson,
  toCanonicalJson,
} from "../src/index.js";

const KEY = "BSA-super-secret-key-12345";
const BODY = {
  query: { original: "hello" },
  web: { results: [{ title: "T", url: "https://x.example/", description: "d" }] },
};
const RATE = {
  "X-RateLimit-Limit": "1, 15000",
  "X-RateLimit-Remaining": "0, 14999",
  "X-RateLimit-Reset": "1, 2500000",
  "X-RateLimit-Policy": "1;w=1, 15000;w=2592000",
};

type Handler = (url: URL, init: RequestInit) => Response | Promise<Response>;
const make = (h: Handler) =>
  new LionSearch({
    apiKey: KEY,
    fetch: ((url: URL, init: RequestInit) => Promise.resolve(h(url, init))) as typeof fetch,
  });
const json = (body: unknown, status = 200, headers: Record<string, string> = {}) =>
  new Response(JSON.stringify(body), { status, headers });

async function kindOf(p: Promise<unknown>): Promise<string> {
  try {
    await p;
  } catch (e) {
    if (e instanceof LionSearchError) return e.kind;
    throw e;
  }
  return "no-error";
}

describe("LionSearch", () => {
  it("sends params and token and parses rate limit", async () => {
    let seen: { url: URL; init: RequestInit } | undefined;
    const c = make((url, init) => {
      seen = { url, init };
      return json(BODY, 200, RATE);
    });
    const r = await c.search("hello world", { lang: "EN", region: "us", count: 5 });
    expect(seen?.url.pathname).toBe("/res/v1/web/search");
    expect(Object.fromEntries(seen!.url.searchParams)).toEqual({
      q: "hello world",
      search_lang: "en",
      country: "US",
      count: "5",
    });
    expect((seen!.init.headers as Record<string, string>)["X-Subscription-Token"]).toBe(KEY);
    expect(r.value.results[0]?.title).toBe("T");
    expect(r.meta.rateLimit?.remaining).toBe("0, 14999");
    expect(r.meta.upstreamMs).toBeGreaterThanOrEqual(0);
  });

  it("news params", async () => {
    const c = make((url) => {
      expect(url.pathname).toBe("/res/v1/news/search");
      expect(url.searchParams.get("freshness")).toBe("pw");
      return json({ query: { original: "n" }, results: [] });
    });
    const r = await c.searchNews("n", { freshness: "pw", count: 50 });
    expect(r.value.kind).toBe(SearchKind.NEWS);
  });

  it.each([
    [{ q: "" }],
    [{ q: "  " }],
    [{ q: "x".repeat(401) }],
    [{ q: "a", count: 0 }],
    [{ q: "a", count: 21 }],
    [{ q: "a", lang: "english" }],
    [{ q: "a", region: "USA" }],
  ])("rejects invalid args %j", async ({ q, ...opts }) => {
    const c = make(() => json(BODY));
    expect(await kindOf(c.search(q, opts))).toBe("invalid_args");
  });

  it("validates freshness", async () => {
    const c = make(() => json(BODY));
    expect(await kindOf(c.searchNews("a", { freshness: "yesterday" }))).toBe("invalid_args");
  });

  it.each([
    [429, "rate_limited"],
    [401, "upstream_error"],
    [403, "upstream_error"],
    [422, "invalid_args"],
    [500, "upstream_error"],
    [503, "upstream_error"],
  ])("maps HTTP %i to %s", async (status, kind) => {
    const c = make(() => new Response("boom", { status }));
    try {
      await c.search("a");
      expect.unreachable();
    } catch (e) {
      expect((e as LionSearchError).kind).toBe(kind);
      expect(String(e)).not.toContain(KEY);
    }
  });

  it("maps timeouts and network errors", async () => {
    const t = make(() => {
      throw new DOMException("slow", "TimeoutError");
    });
    expect(await kindOf(t.search("a"))).toBe("timeout");
    const n = make(() => {
      throw new TypeError(`fetch failed with token ${KEY}`);
    });
    try {
      await n.search("a");
    } catch (e) {
      expect((e as LionSearchError).kind).toBe("upstream_error");
      expect(JSON.stringify(e, Object.getOwnPropertyNames(e))).not.toContain(KEY);
      expect(String((e as Error).stack)).not.toContain(KEY);
    }
  });

  it("rejects non-JSON responses", async () => {
    const c = make(() => new Response("<html>", { status: 200 }));
    expect(await kindOf(c.search("a"))).toBe("upstream_error");
  });

  it("resolves the API key from the environment", () => {
    const old = process.env["BRAVE_SEARCH_API_KEY"];
    try {
      delete process.env["BRAVE_SEARCH_API_KEY"];
      expect(() => new LionSearch()).toThrow(LionSearchError);
      process.env["BRAVE_SEARCH_API_KEY"] = "from-env-key-9999";
      const c = new LionSearch();
      expect(String(c)).not.toContain("from-env-key-9999");
    } finally {
      if (old === undefined) delete process.env["BRAVE_SEARCH_API_KEY"];
      else process.env["BRAVE_SEARCH_API_KEY"] = old;
    }
  });

  it("never reveals the key via toString, JSON, inspect or own properties", () => {
    const c = new LionSearch({ apiKey: KEY });
    for (const s of [
      String(c),
      JSON.stringify(c),
      inspect(c, { depth: 5, showHidden: true }),
      JSON.stringify(Object.getOwnPropertyNames(c)),
      JSON.stringify(Object.getOwnPropertySymbols(c).map(String)),
    ]) {
      expect(s).not.toContain(KEY);
    }
  });

  it("round-trips canonical JSON", async () => {
    const r = await make(() => json(BODY)).search("hello");
    const text = toCanonicalJson(SearchResponseSchema, r.value);
    expect(JSON.parse(text).results[0].url).toBe("https://x.example/");
    expect(toCanonicalJson(SearchResponseSchema, fromCanonicalJson(SearchResponseSchema, text))).toBe(text);
  });
});

describe.skipIf(!process.env["BRAVE_SEARCH_API_KEY"])("live smoke (opt-in)", () => {
  it("searches the real API", async () => {
    const r = await new LionSearch().search("python programming language", { count: 3 });
    expect(r.value.results.length).toBeGreaterThan(0);
  });
});
