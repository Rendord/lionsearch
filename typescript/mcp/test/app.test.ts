import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { LionSearch, Redactor } from "@rendord/lionsearch";
import { App, normalizeQuery, wrapUntrusted } from "../src/app.js";
import { Store, connect } from "../src/db.js";
import { Logger } from "../src/logs.js";
import { FakeBrave } from "./fake-brave.js";

const KEY = "BSAtest-secret-key-0123456789";
const brave = new FakeBrave(KEY);
beforeAll(async () => {
  await brave.start();
});
afterAll(async () => {
  await brave.stop();
});

const stderrLines: string[] = [];
function makeApp(opts: { allowLoopback?: boolean; level?: "debug" | "error" } = {}): App {
  const red = new Redactor([KEY]);
  const client = new LionSearch({
    apiKey: KEY,
    baseUrl: `${brave.base}/res/v1`,
    ...(opts.allowLoopback !== false && { allowAddresses: ["127.0.0.1"] }),
  });
  const store = new Store(connect(join(mkdtempSync(join(tmpdir(), "ls-")), "db.sqlite")), red);
  const app = new App({
    client,
    store,
    logger: new Logger("sess_test", red, opts.level ?? "debug", (l) => stderrLines.push(l)),
    redactor: red,
    sessionId: "sess_test",
  });
  app.startSession();
  return app;
}
afterEach(() => {
  stderrLines.length = 0;
  vi.restoreAllMocks();
});

type Obj = Record<string, any>;
async function call(app: App, tool: string, args: Obj = {}): Promise<[Obj, boolean]> {
  const r = await app.call(tool, args);
  return [JSON.parse(r.text) as Obj, r.isError];
}

describe("tools", () => {
  it("search returns compact results and stores the full response", async () => {
    const app = makeApp();
    const [out, err] = await call(app, "search", { q: "rust ownership", count: 3 });
    expect(err).toBe(false);
    expect(out["search_id"]).toMatch(/^srch_[0-9a-f]{12}$/);
    expect(Object.keys(out["results"][0]).every((k) => ["title", "url", "snippet", "age"].includes(k))).toBe(true);
    expect(out["result_count"]).toBe(2);
    const [full] = await call(app, "get_search", { search_id: out["search_id"] });
    expect(full["response"]["results"][0]["extraSnippets"].length).toBeGreaterThan(0);
    expect(full["response"]["results"][0]["pageAge"]).toBeTruthy();
  });

  it("search_news, list_searches filters", async () => {
    const app = makeApp();
    const [n] = await call(app, "search_news", { q: "mars", freshness: "pw" });
    const [w] = await call(app, "search", { q: "Mars  Rover" });
    expect(n["kind"]).toBe("news");
    expect(w["kind"]).toBe("web");
    expect((await call(app, "list_searches", { query_contains: "MARS" }))[0]["count"]).toBe(2);
    expect((await call(app, "list_searches", { query_contains: "rover", limit: 1 }))[0]["count"]).toBe(1);
    expect((await call(app, "list_searches", { since: "2999-01-01" }))[0]["count"]).toBe(0);
    expect((await call(app, "list_searches", { since: "1h" }))[0]["count"]).toBe(2);
    expect((await call(app, "list_searches", { session_id: "other" }))[0]["count"]).toBe(0);
    expect((await call(app, "list_searches", { query_contains: "100%" }))[0]["count"]).toBe(0);
    expect((await call(app, "get_search", { search_id: n["search_id"] }))[0]["freshness"]).toBe("pw");
  });

  it("list_sessions", async () => {
    const app = makeApp();
    await call(app, "search", { q: "x" });
    const [s] = await call(app, "list_sessions");
    expect(s["sessions"][0]).toMatchObject({
      session_id: "sess_test",
      search_count: 1,
      current: true,
      server: "typescript",
    });
  });

  it("get_html wraps untrusted text and stores it", async () => {
    const app = makeApp();
    const [out, err] = await call(app, "get_html", { url: `${brave.base}/page`, max_chars: 50 });
    expect(err).toBe(false);
    expect(out["text"]).toMatch(/^<untrusted_web_content source="/);
    expect(out["text"]).toMatch(/<\/untrusted_web_content>$/);
    expect(out["truncated"]).toBe(true);
    expect(out["title"]).toBe("Hello & welcome");
    const [full, e2] = await call(app, "get_search", { search_id: out["fetch_id"] });
    expect(e2).toBe(false);
    expect(full["fetch_id"]).toBe(out["fetch_id"]);
  });

  it("the untrusted marker cannot be closed early", async () => {
    const app = makeApp();
    const [out] = await call(app, "get_html", { url: `${brave.base}/evil` });
    expect(out["text"].split("</untrusted_web_content>").length - 1).toBe(1);
    expect(wrapUntrusted('http://x/"><b>', "a")).not.toContain("<b>");
  });

  it("get_html blocks private and non-http destinations", async () => {
    const app = makeApp({ allowLoopback: false });
    for (const url of [`${brave.base}/page`, "file:///etc/passwd"]) {
      const [out, err] = await call(app, "get_html", { url });
      expect(err).toBe(true);
      expect(out["error"]["kind"]).toBe("fetch_blocked");
    }
  });

  it.each([
    ["ratelimit", "rate_limited"],
    ["boom", "upstream_error"],
  ])("upstream failure %s is a tool error (%s)", async (q, kind) => {
    const app = makeApp();
    const [out, err] = await call(app, "search", { q });
    expect(err).toBe(true);
    expect(out["error"]["kind"]).toBe(kind);
    const row = app.store.db.prepare("SELECT * FROM tool_calls ORDER BY rowid DESC").get() as Obj;
    expect(row["is_error"]).toBe(1);
    expect(row["error_kind"]).toBe(kind);
  });

  it.each([
    ["search", {}],
    ["search", { q: 5 }],
    ["search", { q: "a", count: 99 }],
    ["search", { q: "a", bogus: 1 }],
    ["search_news", { q: "a", freshness: "x" }],
    ["get_search", { search_id: "srch_missing" }],
    ["list_searches", { since: "yesterday" }],
    ["list_searches", { limit: 0 }],
    ["nope", {}],
    ["get_html", { url: "" }],
  ])("invalid args: %s %j", async (tool, args) => {
    const [out, err] = await call(makeApp(), tool, args);
    expect(err).toBe(true);
    expect(out["error"]["kind"]).toBe("invalid_args");
  });
});

describe("audit and secrets", () => {
  it("writes an audit row", async () => {
    const app = makeApp();
    await call(app, "search", { q: "audit me", region: "us" });
    const row = app.store.db.prepare("SELECT * FROM tool_calls WHERE tool='search'").get() as Obj;
    expect(JSON.parse(row["args_json"])).toEqual({ q: "audit me", region: "us" });
    expect(row["is_error"]).toBe(0);
    expect(row["upstream_ms"]).not.toBeNull();
    expect(row["response_chars"]).toBeGreaterThan(0);
    expect(row["rl_remaining"]).toBe("0, 14990");
    expect(row["rl_limit"]).toBe("1, 15000");
    // integers must be stored as INTEGER, not REAL (stats and the Python reader rely on it)
    const t = app.store.db.prepare("SELECT typeof(duration_ms) a, typeof(is_error) b FROM tool_calls").get() as Obj;
    expect(t).toEqual({ a: "integer", b: "integer" });
  });

  it("never stores or logs the key, even when typed into a query or URL", async () => {
    const app = makeApp();
    await call(app, "search", { q: `find ${KEY} please` });
    await call(app, "get_html", { url: `${brave.base}/page?x=${KEY}` });
    for (const table of ["sessions", "searches", "fetches", "tool_calls"]) {
      for (const row of app.store.db.prepare(`SELECT * FROM ${table}`).all()) {
        expect(Object.values(row as Obj).join(" ")).not.toContain(KEY);
      }
    }
    expect(stderrLines.join("\n")).not.toContain(KEY);
    expect(stderrLines.length).toBeGreaterThan(0);
  });

  it("logs JSON with the required fields", async () => {
    const app = makeApp();
    await call(app, "search", { q: "logme" });
    const rec = stderrLines.map((l) => JSON.parse(l) as Obj).find((r) => r["event"] === "tool_call")!;
    for (const f of ["ts", "level", "session_id", "call_id", "tool", "event", "duration_ms"]) expect(rec).toHaveProperty(f);
    expect(rec["session_id"]).toBe("sess_test");
    expect(rec["tool"]).toBe("search");
  });
});

it("normalizeQuery", () => {
  expect(normalizeQuery("  Hello\t WORLD \n")).toBe("hello world");
});
