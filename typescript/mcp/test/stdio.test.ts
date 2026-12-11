/** End-to-end over a real stdio subprocess. Needs `npm run build` first. */
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { Client } from "@modelcontextprotocol/sdk/client/index.js";
import { StdioClientTransport } from "@modelcontextprotocol/sdk/client/stdio.js";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import { FakeBrave, ROOT } from "./fake-brave.js";

const KEY = "BSAtest-secret-key-0123456789";
const CLI = fileURLToPath(new URL("../dist/cli.js", import.meta.url));
const brave = new FakeBrave(KEY);
beforeAll(async () => {
  if (!existsSync(CLI)) throw new Error("run `npm run build` before the stdio tests");
  await brave.start();
});
afterAll(async () => {
  await brave.stop();
});

const tmp = () => mkdtempSync(join(tmpdir(), "lsmcp-"));

function serverEnv(db: string, key: string | null = KEY): Record<string, string> {
  const env: Record<string, string> = {};
  for (const [k, v] of Object.entries(process.env)) if (v !== undefined && k !== "BRAVE_SEARCH_API_KEY") env[k] = v;
  if (key) env["BRAVE_SEARCH_API_KEY"] = key;
  Object.assign(env, {
    LIONSEARCH_DB_PATH: db,
    LIONSEARCH_BRAVE_BASE_URL: `${brave.base}/res/v1`,
    LIONSEARCH_UNSAFE_ALLOW_PRIVATE_NETWORKS: "1",
    LIONSEARCH_LOG_LEVEL: "debug",
    NODE_NO_WARNINGS: "1",
  });
  return env;
}

describe("stdio server", () => {
  it("scripted MCP client lists all six tools and calls them", async () => {
    const dir = tmp();
    const db = join(dir, "e2e.sqlite");
    const transport = new StdioClientTransport({ command: process.execPath, args: [CLI], env: serverEnv(db), cwd: dir, stderr: "pipe" });
    let stderr = "";
    transport.stderr?.on("data", (c: Buffer) => (stderr += c.toString()));
    const client = new Client({ name: "test", version: "0" });
    await client.connect(transport);
    try {
      const { tools } = await client.listTools();
      const shared = JSON.parse(readFileSync(join(ROOT, "schema/tools.json"), "utf-8")) as { name: string; inputSchema: unknown }[];
      expect(tools.map((t) => t.name).sort()).toEqual(
        ["get_html", "get_search", "list_searches", "list_sessions", "search", "search_news"],
      );
      expect(Object.fromEntries(tools.map((t) => [t.name, t.inputSchema]))).toEqual(
        Object.fromEntries(shared.map((t) => [t.name, t.inputSchema])),
      );
      const res = await client.callTool({ name: "search", arguments: { q: "hello" } });
      expect(res.isError).toBeFalsy();
      const body = JSON.parse((res.content as { text: string }[])[0]!.text);
      expect(body.results.length).toBeGreaterThan(0);
      const bad = await client.callTool({ name: "search", arguments: { q: "ratelimit" } });
      expect(bad.isError).toBe(true);
      expect(JSON.parse((bad.content as { text: string }[])[0]!.text).error.kind).toBe("rate_limited");
      const page = await client.callTool({ name: "get_html", arguments: { url: `${brave.base}/page` } });
      expect(page.isError).toBeFalsy();
    } finally {
      await client.close();
    }
    expect(stderr).not.toContain(KEY);
    const events = stderr.split("\n").filter((l) => l.startsWith("{")).map((l) => JSON.parse(l).event);
    expect(events).toContain("session_start");
    expect(events).toContain("tool_call");
    expect(readFileSync(db).includes(KEY)).toBe(false);
    if (existsSync(db + "-wal")) expect(readFileSync(db + "-wal").includes(KEY)).toBe(false);
  });

  it("stdout carries only protocol messages", async () => {
    const dir = tmp();
    const msgs: Record<string, unknown>[] = [
      { jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-03-26", capabilities: {}, clientInfo: { name: "t", version: "0" } } },
      { jsonrpc: "2.0", method: "notifications/initialized" },
      { jsonrpc: "2.0", id: 2, method: "tools/list" },
      { jsonrpc: "2.0", id: 3, method: "tools/call", params: { name: "search", arguments: { q: "hello" } } },
      { jsonrpc: "2.0", id: 4, method: "tools/call", params: { name: "search", arguments: { q: "boom" } } },
    ];
    const proc = spawn(process.execPath, [CLI], { cwd: dir, env: serverEnv(join(dir, "p.sqlite")) });
    let stdout = "";
    let stderr = "";
    proc.stdout.on("data", (c: Buffer) => (stdout += c.toString()));
    proc.stderr.on("data", (c: Buffer) => (stderr += c.toString()));
    const done = new Promise<void>((r) => proc.on("close", () => r()));
    for (const m of msgs) {
      proc.stdin.write(JSON.stringify(m) + "\n");
      if ("id" in m) {
        const want = (stdout.match(/\n/g) ?? []).length + 1;
        for (let i = 0; i < 400 && (stdout.match(/\n/g) ?? []).length < want; i++) await new Promise((r) => setTimeout(r, 25));
      }
    }
    proc.stdin.end();
    await done;
    const lines = stdout.split("\n").filter((l) => l.trim());
    expect(lines).toHaveLength(4);
    for (const l of lines) {
      const o = JSON.parse(l);
      expect(o.jsonrpc).toBe("2.0");
      expect(o).toHaveProperty("id");
    }
    expect(stderr).toContain("session_start");
    expect(stdout + stderr).not.toContain(KEY);
  });

  it("exits with a clear message when the key is missing", () => {
    const dir = tmp();
    const p = spawnSync(process.execPath, [CLI], { cwd: dir, env: serverEnv(join(dir, "x.sqlite"), null), input: "", encoding: "utf-8" });
    expect(p.status).toBe(2);
    expect(p.stderr).toContain("BRAVE_SEARCH_API_KEY");
    expect(p.stdout).toBe("");
  });
});
