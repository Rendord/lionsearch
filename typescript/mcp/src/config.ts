import { existsSync, readFileSync } from "node:fs";
import { homedir } from "node:os";
import { join } from "node:path";

export const APP_NAME = "lionsearch";
export const LOG_LEVELS = ["debug", "info", "warn", "error"] as const;
export type LogLevel = (typeof LOG_LEVELS)[number];

/** Load KEY=VALUE lines from `.env` in the working directory. Existing env wins. Dev only. */
export function loadDotenv(path: string = join(process.cwd(), ".env")): void {
  if (!existsSync(path)) return;
  let text: string;
  try {
    text = readFileSync(path, "utf-8");
  } catch {
    return;
  }
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line || line.startsWith("#") || !line.includes("=")) continue;
    const idx = line.indexOf("=");
    const key = line.slice(0, idx).trim().replace(/^export\s+/, "").trim();
    let value = line.slice(idx + 1).trim();
    if (value.length >= 2 && value[0] === value[value.length - 1] && "\"'".includes(value[0] as string)) {
      value = value.slice(1, -1);
    }
    if (key && !(key in process.env)) process.env[key] = value;
  }
}

/** Platform user-data directory, overridable with LIONSEARCH_DB_PATH. */
export function defaultDbPath(): string {
  const override = process.env["LIONSEARCH_DB_PATH"];
  if (override) return override.startsWith("~") ? join(homedir(), override.slice(1)) : override;
  const home = homedir();
  let base: string;
  if (process.platform === "darwin") base = join(home, "Library", "Application Support");
  else if (process.platform === "win32") base = process.env["LOCALAPPDATA"] || join(home, "AppData", "Local");
  else base = process.env["XDG_DATA_HOME"] || join(home, ".local", "share");
  return join(base, APP_NAME, "lionsearch.sqlite");
}

export function logLevel(): LogLevel {
  const level = (process.env["LIONSEARCH_LOG_LEVEL"] ?? "info").trim().toLowerCase();
  return (LOG_LEVELS as readonly string[]).includes(level) ? (level as LogLevel) : "info";
}
