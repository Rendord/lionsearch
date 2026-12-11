import { spawnSync } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { beforeEach, describe, expect, it } from "vitest";
import { loadDotenv } from "../src/config.js";
import { connect } from "../src/db.js";
import { computeStats, percentile, ratio, render } from "../src/stats.js";
import { sinceCutoff } from "../src/timeparse.js";
import type { DatabaseSync } from "node:sqlite";

const CLI = fileURLToPath(new URL("../dist/cli.js", import.meta.url));

export function seed(db: DatabaseSync): void {
  db.exec("INSERT INTO sessions VALUES ('s1','2026-01-01T00:00:00.000Z','python','0.1.0')");
  db.exec("INSERT INTO sessions VALUES ('s2','2026-01-01T01:00:00.000Z','typescript','0.1.0')");
  const calls: [string, number, number | null, string | null, string | null, string][] = [
    ["search", 0, 100, "1, 15000", "0, 14000", "2026-01-01T00:00:00.000Z"],
    ["search", 0, 200, "1, 15000", "0, 13999", "2026-01-01T00:00:10.000Z"],
    ["search", 1, 300, null, null, "2026-01-01T00:00:20.000Z"],
    ["search", 0, 400, "1, 15000", "0, 13998", "2026-01-01T00:00:30.000Z"],
    ["get_html", 0, 50, null, null, "2026-01-01T00:00:40.000Z"],
    ["list_sessions", 0, null, null, null, "2026-01-01T00:00:50.000Z"],
  ];
  const ins = db.prepare("INSERT INTO tool_calls VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)");
  calls.forEach(([tool, err, up, lim, rem, at], i) =>
    ins.run(`c${i}`, "s1", tool, "{}", at, 5, up, err, err ? "upstream_error" : null, 10, lim, rem, null, null),
  );
  const s = db.prepare("INSERT INTO searches VALUES (?,?,?,?,?,?,NULL,NULL,NULL,?,0,'{}')");
  const rows: [string, string, string, string, string, string][] = [
    ["a1", "s1", "web", "Rust", "rust", "2026-01-01T00:00:00.000Z"],
    ["a2", "s1", "web", "rust ", "rust", "2026-01-01T00:01:00.000Z"],
    ["a3", "s1", "news", "RUST", "rust", "2026-01-01T00:02:00.000Z"],
    ["a4", "s1", "web", "slow", "slow", "2026-01-01T00:00:00.000Z"],
    ["a5", "s1", "web", "slow", "slow", "2026-01-01T01:00:00.000Z"],
    ["a6", "s1", "web", "slow", "slow", "2026-01-01T02:00:00.000Z"],
    ["a7", "s2", "web", "rust", "rust", "2026-01-01T00:00:00.000Z"],
  ];
  for (const [id, sess, kind, q, nq, at] of rows) s.run(id, sess, "c0", kind, q, nq, at);
}

let dbPath: string;
beforeEach(() => {
  dbPath = join(mkdtempSync(join(tmpdir(), "lsstats-")), "stats.sqlite");
  const db = connect(dbPath);
  seed(db);
  db.close();
});

describe("stats", () => {
  it("percentile (nearest rank) and ratio rounding", () => {
    expect(percentile([], 50)).toBeNull();
    expect(percentile([5], 95)).toBe(5);
    expect(percentile([1, 2, 3, 4], 50)).toBe(2);
    expect(percentile([1, 2, 3, 4], 95)).toBe(4);
    expect(percentile(Array.from({ length: 100 }, (_, i) => i + 1), 95)).toBe(95);
    expect(ratio(1, 32)).toBe("0.0313"); // half-up, float-free
    expect(ratio(0, 0)).toBe("0.0000");
    expect(ratio(1, 1)).toBe("1.0000");
  });

  it("computes totals, per-tool numbers, quota and loops", () => {
    const s = computeStats(connect(dbPath, { readOnly: true })) as any;
    expect(s.totals).toEqual({ calls: 6, errors: 1, error_ratio: "0.1667" });
    expect(s.tools.search).toMatchObject({ calls: 4, errors: 1, error_ratio: "0.2500", upstream_p50_ms: 200, upstream_p95_ms: 400 });
    expect(s.tools.list_sessions.upstream_p50_ms).toBeNull();
    expect(s.quota).toEqual({ as_of: "2026-01-01T00:00:30.000Z", limit: "1, 15000", remaining: "0, 13998", last_window_remaining: 13998 });
    expect(s.loops).toEqual([
      { session_id: "s1", query: "rust", count: 3, first_at: "2026-01-01T00:00:00.000Z", last_at: "2026-01-01T00:02:00.000Z" },
    ]);
  });

  it("loop threshold, window and since", () => {
    const db = connect(dbPath, { readOnly: true });
    expect((computeStats(db, { loopThreshold: 4 }) as any).loops).toEqual([]);
    const wide = computeStats(db, { loopThreshold: 3, loopWindow: "3h" }) as any;
    expect(new Set(wide.loops.map((x: any) => x.query))).toEqual(new Set(["rust", "slow"]));
    const now = new Date("2026-01-01T00:01:00.000Z");
    const s = computeStats(db, { since: "30s", now }) as any;
    expect(s.totals.calls).toBe(3);
    expect(s.since).toBe("2026-01-01T00:00:30.000Z");
    expect((computeStats(db, { since: "2026-01-02" }) as any).totals.calls).toBe(0);
  });

  it("CLI prints the same JSON; bad --since exits 2", () => {
    const run = (...a: string[]) => spawnSync(process.execPath, [CLI, "stats", "--db", dbPath, ...a], { encoding: "utf-8" });
    const ok = run();
    expect(ok.status).toBe(0);
    expect(ok.stdout.trim()).toBe(render(computeStats(connect(dbPath, { readOnly: true }))));
    const bad = run("--since", "soon");
    expect(bad.status).toBe(2);
    expect(bad.stderr).toMatch(/duration|ISO/);
  });
});

describe("time parsing", () => {
  it("rejects impossible dates and normalises offsets", () => {
    expect(() => sinceCutoff("2026-02-30")).toThrow();
    expect(sinceCutoff("2026-01-31T12:00:00+02:00")).toBe("2026-01-31T10:00:00.000Z");
    expect(sinceCutoff("2026-01-31")).toBe("2026-01-31T00:00:00.000Z");
  });
});

describe("dotenv", () => {
  it("parses, and the real environment wins", () => {
    const f = join(mkdtempSync(join(tmpdir(), "lsenv-")), "dotenv-sample");
    writeFileSync(f, '# c\nFOO_LS=bar\nexport QUOTED_LS="a b"\nKEPT_LS=new\n\nbad line\n');
    delete process.env["FOO_LS"];
    delete process.env["QUOTED_LS"];
    process.env["KEPT_LS"] = "existing";
    loadDotenv(f);
    expect(process.env["FOO_LS"]).toBe("bar");
    expect(process.env["QUOTED_LS"]).toBe("a b");
    expect(process.env["KEPT_LS"]).toBe("existing");
  });
});
