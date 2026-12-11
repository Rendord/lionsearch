import type { Redactor } from "@rendord/lionsearch";
import { LOG_LEVELS, type LogLevel } from "./config.js";
import { nowIso } from "./timeparse.js";

/** Structured JSON logging to stderr. Nothing here touches stdout. */
export class Logger {
  readonly #threshold: number;

  constructor(
    readonly sessionId: string,
    private readonly redactor: Redactor,
    level: LogLevel = "info",
    private readonly write: (line: string) => void = (l) => process.stderr.write(l + "\n"),
  ) {
    this.#threshold = LOG_LEVELS.indexOf(level);
  }

  log(level: LogLevel, event: string, fields: Record<string, unknown> = {}): void {
    if (LOG_LEVELS.indexOf(level) < this.#threshold) return;
    const { call_id = null, tool = null, duration_ms = null, ...rest } = fields;
    const record = {
      ts: nowIso(),
      level,
      session_id: this.sessionId,
      call_id,
      tool,
      event,
      duration_ms,
      ...rest,
    };
    this.write(this.redactor.redact(JSON.stringify(record)));
  }
  debug = (event: string, f?: Record<string, unknown>) => this.log("debug", event, f);
  info = (event: string, f?: Record<string, unknown>) => this.log("info", event, f);
  warn = (event: string, f?: Record<string, unknown>) => this.log("warn", event, f);
  error = (event: string, f?: Record<string, unknown>) => this.log("error", event, f);
}
