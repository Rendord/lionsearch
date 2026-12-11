#!/usr/bin/env node
/** `lionsearch-mcp` command line: serve (default) and stats. */
import { parseArgs } from "node:util";
import { LionSearchError } from "@rendord/lionsearch";
import { defaultDbPath, loadDotenv } from "./config.js";

async function stats(argv: string[]): Promise<number> {
  const { values } = parseArgs({
    args: argv,
    options: {
      since: { type: "string" },
      db: { type: "string" },
      "loop-threshold": { type: "string", default: "3" },
      "loop-window": { type: "string", default: "10m" },
    },
  });
  const { connect } = await import("./db.js");
  const { computeStats, render } = await import("./stats.js");
  const path = values.db ?? defaultDbPath();
  let db;
  try {
    db = connect(path, { readOnly: true });
  } catch (e) {
    process.stderr.write(`lionsearch-mcp: cannot open database ${path}: ${(e as Error).message}\n`);
    return 1;
  }
  try {
    const result = computeStats(db, {
      since: values.since,
      loopThreshold: Number(values["loop-threshold"]),
      loopWindow: values["loop-window"] as string,
    });
    process.stdout.write(render(result) + "\n");
    return 0;
  } catch (e) {
    if (e instanceof LionSearchError) {
      process.stderr.write(`lionsearch-mcp: ${e.message}\n`);
      return 2;
    }
    throw e;
  } finally {
    db.close();
  }
}

async function main(): Promise<void> {
  const [command, ...rest] = process.argv.slice(2);
  loadDotenv();
  if (command === "stats") {
    process.exitCode = await stats(rest);
    return;
  }
  if (command !== undefined && command !== "serve") {
    process.stderr.write(`usage: lionsearch-mcp [serve | stats [--since 24h] [--db PATH] [--loop-threshold N] [--loop-window 10m]]\n`);
    process.exitCode = 2;
    return;
  }
  const { serve } = await import("./server.js");
  await serve();
}

main().catch((e: unknown) => {
  process.stderr.write(`lionsearch-mcp: ${e instanceof Error ? e.message : String(e)}\n`);
  process.exit(1);
});
