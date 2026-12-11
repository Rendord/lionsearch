/** `lionsearch-mcp stats`. Mirrors the Python implementation exactly. */
import type { DatabaseSync } from "node:sqlite";
import { stableStringify } from "@rendord/lionsearch";
import { parseDurationSeconds, parseInstant, sinceCutoff } from "./timeparse.js";

type Json = string | number | boolean | null | Json[] | { [k: string]: Json };

export function percentile(sorted: number[], p: number): number | null {
  if (sorted.length === 0) return null;
  const rank = Math.ceil((p / 100) * sorted.length);
  return sorted[Math.max(rank, 1) - 1] as number;
}

/** errors/calls as a 4-decimal string, rounded half up with integer maths (float-free). */
export function ratio(errors: number, calls: number): string {
  const scaled = calls ? Math.floor((errors * 20000 + calls) / (2 * calls)) : 0;
  return `${Math.floor(scaled / 10000)}.${String(scaled % 10000).padStart(4, "0")}`;
}

interface CallRow {
  tool: string;
  is_error: number;
  upstream_ms: number | null;
}

export interface StatsOptions {
  since?: string | undefined;
  loopThreshold?: number;
  loopWindow?: string;
  now?: Date;
}

export function computeStats(db: DatabaseSync, opts: StatsOptions = {}): Record<string, Json> {
  const loopThreshold = opts.loopThreshold ?? 3;
  const loopWindow = opts.loopWindow ?? "10m";
  const cutoff = opts.since ? sinceCutoff(opts.since, opts.now ?? new Date()) : null;
  const windowMs = parseDurationSeconds(loopWindow) * 1000;
  const args = cutoff ? [cutoff] : [];

  const calls = db
    .prepare(
      `SELECT tool, is_error, upstream_ms FROM tool_calls ${cutoff ? "WHERE started_at >= ?" : ""} ORDER BY started_at, rowid`,
    )
    .all(...args) as unknown as CallRow[];

  const per = new Map<string, { calls: number; errors: number; lat: number[] }>();
  for (const r of calls) {
    const t = per.get(r.tool) ?? { calls: 0, errors: 0, lat: [] };
    per.set(r.tool, t);
    t.calls += 1;
    t.errors += r.is_error ? 1 : 0;
    if (r.upstream_ms !== null) t.lat.push(r.upstream_ms);
  }
  const tools: Record<string, Json> = {};
  let totalCalls = 0;
  let totalErrors = 0;
  for (const name of [...per.keys()].sort()) {
    const t = per.get(name)!;
    const lat = [...t.lat].sort((a, b) => a - b);
    tools[name] = {
      calls: t.calls,
      errors: t.errors,
      error_ratio: ratio(t.errors, t.calls),
      upstream_p50_ms: percentile(lat, 50),
      upstream_p95_ms: percentile(lat, 95),
    };
    totalCalls += t.calls;
    totalErrors += t.errors;
  }

  const q = db
    .prepare(
      `SELECT started_at, rl_limit, rl_remaining FROM tool_calls WHERE rl_remaining IS NOT NULL${
        cutoff ? " AND started_at >= ?" : ""
      } ORDER BY started_at DESC, rowid DESC LIMIT 1`,
    )
    .get(...args) as { started_at: string; rl_limit: string | null; rl_remaining: string } | undefined;
  let quota: Json = null;
  if (q) {
    const last = (q.rl_remaining.split(",").pop() ?? "").trim();
    quota = {
      as_of: q.started_at,
      limit: q.rl_limit,
      remaining: q.rl_remaining,
      last_window_remaining: /^\d+$/.test(last) ? Number(last) : null,
    };
  }

  const rows = db
    .prepare(
      `SELECT session_id, normalized_query, created_at FROM searches ${
        cutoff ? "WHERE created_at >= ?" : ""
      } ORDER BY session_id, normalized_query, created_at, rowid`,
    )
    .all(...args) as { session_id: string; normalized_query: string; created_at: string }[];
  const groups = new Map<string, { session_id: string; query: string; stamps: string[] }>();
  for (const r of rows) {
    const key = JSON.stringify([r.session_id, r.normalized_query]);
    const g = groups.get(key) ?? { session_id: r.session_id, query: r.normalized_query, stamps: [] };
    groups.set(key, g);
    g.stamps.push(r.created_at);
  }
  const loops: Json[] = [];
  for (const g of groups.values()) {
    const ms = g.stamps.map((s) => parseInstant(s).getTime());
    let bestI = 0;
    let bestN = 0;
    for (let i = 0; i < ms.length; i++) {
      let n = 0;
      for (let j = i; j < ms.length; j++) if ((ms[j] as number) - (ms[i] as number) <= windowMs) n++;
      if (n > bestN) {
        bestI = i;
        bestN = n;
      }
    }
    if (bestN >= loopThreshold) {
      let lastI = bestI;
      for (let j = bestI; j < ms.length; j++) if ((ms[j] as number) - (ms[bestI] as number) <= windowMs) lastI = j;
      loops.push({
        session_id: g.session_id,
        query: g.query,
        count: bestN,
        first_at: g.stamps[bestI] as string,
        last_at: g.stamps[lastI] as string,
      });
    }
  }

  return {
    since: cutoff,
    totals: { calls: totalCalls, errors: totalErrors, error_ratio: ratio(totalErrors, totalCalls) },
    tools,
    quota,
    loops,
    loop_detection: { threshold: loopThreshold, window: loopWindow },
  };
}

export const render = (stats: Record<string, Json>): string => stableStringify(stats, 2);
