import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { LionSearch, LionSearchError, isPublicAddress } from "../src/index.js";
import { NetGuard } from "../src/netguard.js";
import { LocalServer } from "./helpers.js";

const srv = new LocalServer();
beforeAll(async () => {
  await srv.start();
});
afterAll(async () => {
  await srv.stop();
});

const client = (o: Record<string, unknown> = {}) =>
  new LionSearch({ apiKey: "k-test-key-1234", allowAddresses: ["127.0.0.1"], ...o });

async function kindOf(p: Promise<unknown>): Promise<string> {
  try {
    await p;
  } catch (e) {
    if (e instanceof LionSearchError) return e.kind;
    throw e;
  }
  return "no-error";
}

describe("isPublicAddress", () => {
  it.each([
    ["8.8.8.8", true],
    ["93.184.216.34", true],
    ["2606:4700:4700::1111", true],
    ["127.0.0.1", false],
    ["10.0.0.5", false],
    ["192.168.1.1", false],
    ["172.16.0.1", false],
    ["169.254.169.254", false],
    ["100.64.0.1", false],
    ["0.0.0.0", false],
    ["::1", false],
    ["fe80::1", false],
    ["fc00::1", false],
    ["::ffff:127.0.0.1", false],
    ["::ffff:8.8.8.8", true],
    ["224.0.0.1", false],
    ["64:ff9b::7f00:1", false],
    ["not-an-ip", false],
  ])("%s -> %s", (addr, expected) => {
    expect(isPublicAddress(addr)).toBe(expected);
  });
});

describe("NetGuard.checkUrl", () => {
  it.each([
    "ftp://example.com/x",
    "file:///etc/passwd",
    "http://127.0.0.1/",
    "http://[::1]/",
    "http://169.254.169.254/latest/meta-data",
    "http://10.1.2.3:8080/",
    "http://user:pw@example.com/",
    "http://0x7f.1/",
    "http://2130706433/",
    "http://[::ffff:7f00:1]/",
  ])("blocks %s", (url) => {
    expect(() => new NetGuard().checkUrl(url)).toThrow(LionSearchError);
  });
});

describe("fetchText", () => {
  it("blocks loopback by default (before connecting)", async () => {
    srv.add("/p", "<p>hi</p>");
    srv.hits = [];
    const c = new LionSearch({ apiKey: "k-test-key-1234" });
    expect(await kindOf(c.fetchText(`${srv.base}/p`))).toBe("fetch_blocked");
    expect(srv.hits).toEqual([]);
  });

  it("blocks hostnames that resolve to private addresses at connect time", async () => {
    const c = new LionSearch({ apiKey: "k-test-key-1234" });
    expect(await kindOf(c.fetchText(`http://localhost:${srv.port}/p`))).toBe("fetch_blocked");
    expect(srv.hits).toEqual([]);
  });

  it("extracts text", async () => {
    srv.add("/t", "<html><title>T</title><body><p>Hello <b>world</b></p></body></html>");
    const r = await client().fetchText(`${srv.base}/t`);
    expect(r.value.text).toBe("Hello world");
    expect(r.value.title).toBe("T");
    expect(r.value.status).toBe(200);
    expect(r.value.contentType).toBe("text/html");
    expect(r.value.truncated).toBe(false);
  });

  it("truncates", async () => {
    srv.add("/long", "x".repeat(500), { type: "text/plain" });
    const r = await client().fetchText(`${srv.base}/long`, { maxChars: 100 });
    expect(r.value.text.length).toBe(100);
    expect(r.value.truncated).toBe(true);
    expect(r.value.originalLength).toBe(500);
  });

  it("re-validates every redirect hop", async () => {
    srv.add("/r", "", { status: 302, headers: { Location: "http://169.254.169.254/latest" } });
    expect(await kindOf(client().fetchText(`${srv.base}/r`))).toBe("fetch_blocked");
  });

  it("follows redirects and limits loops", async () => {
    srv.add("/a", "", { status: 302, headers: { Location: "/b" } });
    srv.add("/b", "done", { type: "text/plain" });
    srv.add("/loop", "", { status: 302, headers: { Location: "/loop" } });
    const c = client();
    const r = await c.fetchText(`${srv.base}/a`);
    expect(r.value.text).toBe("done");
    expect(r.value.finalUrl.endsWith("/b")).toBe(true);
    expect(await kindOf(c.fetchText(`${srv.base}/loop`))).toBe("fetch_blocked");
  });

  it("enforces content-type and size limits", async () => {
    srv.add("/img", Buffer.from([0x89, 0x50, 0x4e, 0x47]), { type: "image/png" });
    srv.add("/big", "y".repeat(5000), { type: "text/plain" });
    const c = client({ fetchMaxBytes: 1000 });
    expect(await kindOf(c.fetchText(`${srv.base}/img`))).toBe("fetch_blocked");
    expect(await kindOf(c.fetchText(`${srv.base}/big`))).toBe("fetch_blocked");
  });

  it.each([
    [404, "upstream_error"],
    [403, "fetch_blocked"],
    [429, "rate_limited"],
    [500, "upstream_error"],
  ])("HTTP %i -> %s", async (status, kind) => {
    srv.add("/e", "err", { type: "text/plain", status });
    expect(await kindOf(client().fetchText(`${srv.base}/e`))).toBe(kind);
  });

  it("never sends the API key to fetched sites", async () => {
    srv.add("/h", "ok", { type: "text/plain" });
    await client().fetchText(`${srv.base}/h`);
    expect(srv.lastHeaders["x-subscription-token"]).toBeUndefined();
    expect(JSON.stringify(srv.lastHeaders)).not.toContain("k-test-key-1234");
    expect(srv.lastHeaders["host"]).toBe(`127.0.0.1:${srv.port}`);
  });

  it("times out", async () => {
    const slow = new LocalServer();
    slow.server.removeAllListeners("request");
    slow.server.on("request", () => {
      /* never respond */
    });
    await slow.start();
    try {
      const c = client({ fetchTimeoutMs: 200 });
      expect(await kindOf(c.fetchText(`${slow.base}/x`))).toBe("timeout");
    } finally {
      await slow.stop();
    }
  });
});
