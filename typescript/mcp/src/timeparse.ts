import { LionSearchError } from "@rendord/lionsearch";

const DURATION = /^(\d+)([smhdw])$/;
const UNIT: Record<string, number> = { s: 1, m: 60, h: 3600, d: 86400, w: 604800 };
const ISO = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2})(?:\.(\d{1,3}))?)?(Z|[+-]\d{2}:\d{2})?)?$/;

/** UTC timestamp with millisecond precision: 2026-01-31T12:34:56.789Z. */
export const fmt = (d: Date): string => d.toISOString();
export const nowIso = (): string => fmt(new Date());

export function parseDurationSeconds(text: string): number {
  const m = DURATION.exec(text.trim());
  if (!m) throw new LionSearchError("invalid_args", `duration '${text}' must look like 30m, 24h or 7d`);
  return Number(m[1]) * (UNIT[m[2] as string] as number);
}

/** ISO-8601 date/datetime (naive = UTC) -> Date. */
export function parseInstant(text: string): Date {
  const m = ISO.exec(text.trim());
  if (!m) {
    throw new LionSearchError(
      "invalid_args",
      `time '${text}' must be ISO-8601 (2026-01-31 or 2026-01-31T12:00:00Z)`,
    );
  }
  const [, y, mo, d, hh, mi, ss, ms, tz] = m;
  const year = Number(y);
  const month = Number(mo);
  const day = Number(d);
  const date = new Date(
    Date.UTC(year, month - 1, day, Number(hh ?? 0), Number(mi ?? 0), Number(ss ?? 0), Number((ms ?? "0").padEnd(3, "0"))),
  );
  // Date.UTC rolls over invalid values (Feb 30); reject them like Python's datetime does.
  if (
    date.getUTCFullYear() !== year ||
    date.getUTCMonth() !== month - 1 ||
    date.getUTCDate() !== day ||
    Number(hh ?? 0) > 23 ||
    Number(mi ?? 0) > 59 ||
    Number(ss ?? 0) > 59
  ) {
    throw new LionSearchError("invalid_args", `time '${text}' is not a valid date`);
  }
  if (tz && tz !== "Z") {
    const sign = tz[0] === "+" ? 1 : -1;
    date.setTime(date.getTime() - sign * (Number(tz.slice(1, 3)) * 3600 + Number(tz.slice(4, 6)) * 60) * 1000);
  }
  return date;
}

/** `since` accepts a duration (24h) or an ISO instant; returns a stored-format timestamp. */
export function sinceCutoff(text: string, now: Date = new Date()): string {
  const t = text.trim();
  if (DURATION.test(t)) return fmt(new Date(now.getTime() - parseDurationSeconds(t) * 1000));
  return fmt(parseInstant(t));
}
