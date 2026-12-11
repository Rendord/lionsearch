/** Tool logic, independent of the MCP transport. Mirrors python/mcp/.../app.py. */
import { randomUUID } from "node:crypto";
import {
  FetchResultSchema,
  LionSearch,
  LionSearchError,
  SearchResponseSchema,
  fromCanonicalJson,
  stableStringify,
  toCanonicalJson,
  type Redactor,
  type ResponseMeta,
  type SearchResponse,
} from "@rendord/lionsearch";
import type { JsonValue } from "@bufbuild/protobuf";
import { VERSION } from "./version.js";
import type { Logger } from "./logs.js";
import type { Row, Store } from "./db.js";
import { nowIso, sinceCutoff } from "./timeparse.js";

export const DEFAULT_MAX_CHARS = 20_000;
export const DEFAULT_LIST_LIMIT = 20;
export const MAX_LIST_LIMIT = 200;

type Args = Record<string, unknown>;
type Payload = Record<string, JsonValue>;

export const normalizeQuery = (q: string): string =>
  q.toLowerCase().replace(/[ \t\n\f\v\r\u00a0]+/g, " ").replace(/^ +| +$/g, "");

export const newId = (prefix: string): string => `${prefix}_${randomUUID().replace(/-/g, "").slice(0, 12)}`;

const dumps = (obj: Payload): string => stableStringify(obj as JsonValue);

/** Mark fetched page text as untrusted data. The closing tag is neutralised in the body. */
export function wrapUntrusted(url: string, text: string): string {
  const safeUrl = url
    .replace(/"/g, "%22")
    .replace(/</g, "%3C")
    .replace(/>/g, "%3E")
    .replace(/\n/g, "%0A")
    .replace(/\r/g, "%0D");
  const body = text.replace(/<\/untrusted_web_content/gi, "&lt;/untrusted_web_content");
  return `<untrusted_web_content source="${safeUrl}">\n${body}\n</untrusted_web_content>`;
}

const bad = (message: string) => new LionSearchError("invalid_args", message);

function checkKeys(args: Args, allowed: string[]): void {
  const extra = Object.keys(args).filter((k) => !allowed.includes(k)).sort();
  if (extra.length) throw bad(`unexpected argument(s): ${extra.join(", ")}`);
}
function optStr(args: Args, key: string): string | undefined {
  const v = args[key];
  if (v === undefined || v === null) return undefined;
  if (typeof v !== "string") throw bad(`${key} must be a string`);
  return v;
}
function reqStr(args: Args, key: string): string {
  const v = optStr(args, key);
  if (v === undefined || v.trim() === "") throw bad(`${key} is required`);
  return v;
}
function optInt(args: Args, key: string, lo: number, hi?: number): number | undefined {
  const v = args[key];
  if (v === undefined || v === null) return undefined;
  if (typeof v !== "number" || !Number.isInteger(v) || v < lo || (hi !== undefined && v > hi)) {
    throw bad(`${key} must be ${hi === undefined ? `at least ${lo}` : `an integer from ${lo} to ${hi}`}`);
  }
  return v;
}

export interface Outcome {
  payload: Payload;
  meta?: ResponseMeta | undefined;
}
export interface ToolResult {
  text: string;
  isError: boolean;
  errorKind: string | null;
}

export interface AppDeps {
  client: LionSearch;
  store: Store;
  logger: Logger;
  redactor: Redactor;
  sessionId: string;
  server?: string;
}

export class App {
  readonly client: LionSearch;
  readonly store: Store;
  readonly logger: Logger;
  readonly redactor: Redactor;
  readonly sessionId: string;
  readonly server: string;

  constructor(d: AppDeps) {
    this.client = d.client;
    this.store = d.store;
    this.logger = d.logger;
    this.redactor = d.redactor;
    this.sessionId = d.sessionId;
    this.server = d.server ?? "typescript";
  }

  startSession(): void {
    this.store.addSession(this.sessionId, nowIso(), this.server, VERSION);
    this.logger.info("session_start", { server: this.server, version: VERSION });
  }

  async call(tool: string, rawArgs: Args | undefined): Promise<ToolResult> {
    const args = rawArgs ?? {};
    const callId = newId("call");
    const startedAt = nowIso();
    const t0 = performance.now();
    let meta: ResponseMeta | undefined;
    let errorKind: string | null = null;
    let text: string;
    let isError: boolean;
    this.logger.debug("tool_start", { call_id: callId, tool });
    try {
      const outcome = await this.#dispatch(tool, args, callId);
      meta = outcome.meta;
      text = dumps(outcome.payload);
      isError = false;
    } catch (e) {
      isError = true;
      if (e instanceof LionSearchError) {
        errorKind = e.kind;
        text = dumps({ error: { kind: e.kind, message: this.redactor.redact(e.message) } });
      } else {
        errorKind = "upstream_error";
        const name = e instanceof Error ? e.name : "Error";
        this.logger.error("tool_exception", {
          call_id: callId,
          tool,
          trace: this.redactor.redact(e instanceof Error ? (e.stack ?? name) : String(e)),
        });
        text = dumps({
          error: { kind: errorKind, message: this.redactor.redact(`unexpected server error: ${name}`) },
        });
      }
    }
    const durationMs = Math.floor(performance.now() - t0);
    const rl = meta?.rateLimit;
    try {
      this.store.addToolCall({
        call_id: callId,
        session_id: this.sessionId,
        tool,
        args_json: this.redactor.redact(dumps(args as Payload)),
        started_at: startedAt,
        duration_ms: durationMs,
        upstream_ms: meta ? meta.upstreamMs : null,
        is_error: isError ? 1 : 0,
        error_kind: errorKind,
        response_chars: [...text].length,
        rl_limit: rl?.limit ?? null,
        rl_remaining: rl?.remaining ?? null,
        rl_reset: rl?.reset ?? null,
        rl_policy: rl?.policy ?? null,
      });
    } catch (e) {
      this.logger.error("audit_write_failed", { call_id: callId, error: e instanceof Error ? e.name : "Error" });
    }
    this.logger.info("tool_call", {
      call_id: callId,
      tool,
      duration_ms: durationMs,
      upstream_ms: meta ? meta.upstreamMs : null,
      is_error: isError,
      error_kind: errorKind,
      response_chars: [...text].length,
    });
    return { text, isError, errorKind };
  }

  async #dispatch(tool: string, args: Args, callId: string): Promise<Outcome> {
    switch (tool) {
      case "search":
        return this.#search(args, callId);
      case "search_news":
        return this.#searchNews(args, callId);
      case "get_html":
        return this.#getHtml(args, callId);
      case "get_search":
        return this.#getSearch(args);
      case "list_searches":
        return this.#listSearches(args);
      case "list_sessions":
        return this.#listSessions(args);
      default:
        throw bad(`unknown tool '${tool}'`);
    }
  }

  static compact(resp: SearchResponse): Payload[] {
    return resp.results.map((r) => {
      const item: Payload = { title: r.title, url: r.url, snippet: r.snippet };
      if (r.age !== undefined) item["age"] = r.age;
      return item;
    });
  }

  #storeSearch(
    kind: string,
    callId: string,
    q: string,
    lang: string | undefined,
    region: string | undefined,
    freshness: string | undefined,
    resp: SearchResponse,
  ): Outcome {
    const searchId = newId("srch");
    this.store.addSearch({
      search_id: searchId,
      session_id: this.sessionId,
      call_id: callId,
      kind,
      query: q,
      normalized_query: normalizeQuery(q),
      lang: lang ?? null,
      region: region ?? null,
      freshness: freshness ?? null,
      created_at: nowIso(),
      result_count: resp.results.length,
      response_json: toCanonicalJson(SearchResponseSchema, resp),
    });
    const payload: Payload = {
      search_id: searchId,
      session_id: this.sessionId,
      kind,
      query: resp.query,
      result_count: resp.results.length,
      more_results_available: resp.moreResultsAvailable,
      results: App.compact(resp),
    };
    if (resp.alteredQuery !== undefined) payload["altered_query"] = resp.alteredQuery;
    return { payload };
  }

  async #search(args: Args, callId: string): Promise<Outcome> {
    checkKeys(args, ["q", "lang", "region", "count"]);
    const q = reqStr(args, "q");
    const lang = optStr(args, "lang");
    const region = optStr(args, "region");
    const count = optInt(args, "count", 1, 20);
    const res = await this.client.search(q, {
      ...(lang !== undefined && { lang }),
      ...(region !== undefined && { region }),
      ...(count !== undefined && { count }),
    });
    return { ...this.#storeSearch("web", callId, q, lang, region, undefined, res.value), meta: res.meta };
  }

  async #searchNews(args: Args, callId: string): Promise<Outcome> {
    checkKeys(args, ["q", "lang", "region", "count", "freshness"]);
    const q = reqStr(args, "q");
    const lang = optStr(args, "lang");
    const region = optStr(args, "region");
    const count = optInt(args, "count", 1, 50);
    const freshness = optStr(args, "freshness");
    const res = await this.client.searchNews(q, {
      ...(lang !== undefined && { lang }),
      ...(region !== undefined && { region }),
      ...(count !== undefined && { count }),
      ...(freshness !== undefined && { freshness }),
    });
    return { ...this.#storeSearch("news", callId, q, lang, region, freshness, res.value), meta: res.meta };
  }

  async #getHtml(args: Args, callId: string): Promise<Outcome> {
    checkKeys(args, ["url", "max_chars"]);
    const url = reqStr(args, "url");
    const maxChars = optInt(args, "max_chars", 1) || DEFAULT_MAX_CHARS;
    const res = await this.client.fetchText(url, { maxChars });
    const v = res.value;
    const fetchId = newId("fetch");
    this.store.addFetch({
      fetch_id: fetchId,
      session_id: this.sessionId,
      call_id: callId,
      url,
      created_at: nowIso(),
      response_json: toCanonicalJson(FetchResultSchema, v),
    });
    const payload: Payload = {
      fetch_id: fetchId,
      session_id: this.sessionId,
      url: v.url,
      final_url: v.finalUrl,
      status: v.status,
      content_type: v.contentType,
      truncated: v.truncated,
      original_length: v.originalLength,
      text: wrapUntrusted(v.finalUrl, v.text),
    };
    if (v.title !== undefined) payload["title"] = v.title;
    return { payload, meta: res.meta };
  }

  async #getSearch(args: Args): Promise<Outcome> {
    checkKeys(args, ["search_id"]);
    const sid = reqStr(args, "search_id");
    if (sid.startsWith("fetch_")) {
      const row = this.store.getFetch(sid);
      if (!row) throw bad(`unknown fetch_id '${sid}'`);
      const json = row["response_json"] as string;
      const fetched = fromCanonicalJson(FetchResultSchema, json);
      const stored = JSON.parse(json) as Payload;
      stored["text"] = wrapUntrusted(fetched.finalUrl, fetched.text);
      return {
        payload: {
          fetch_id: sid,
          session_id: row["session_id"] as string,
          created_at: row["created_at"] as string,
          response: stored,
        },
      };
    }
    const row = this.store.getSearch(sid);
    if (!row) throw bad(`unknown search_id '${sid}'`);
    const payload: Payload = {
      search_id: row["search_id"] as string,
      session_id: row["session_id"] as string,
      kind: row["kind"] as string,
      query: row["query"] as string,
      created_at: row["created_at"] as string,
      response: JSON.parse(row["response_json"] as string) as Payload,
    };
    for (const k of ["lang", "region", "freshness"]) if (row[k] !== null) payload[k] = row[k] as string;
    return { payload };
  }

  async #listSearches(args: Args): Promise<Outcome> {
    checkKeys(args, ["query_contains", "session_id", "since", "limit"]);
    const since = optStr(args, "since");
    const limit = optInt(args, "limit", 1, MAX_LIST_LIMIT) || DEFAULT_LIST_LIMIT;
    const rows = this.store.listSearches(
      optStr(args, "query_contains") ?? null,
      optStr(args, "session_id") ?? null,
      since ? sinceCutoff(since) : null,
      limit,
    );
    return {
      payload: {
        count: rows.length,
        searches: rows.map((r: Row) => ({
          search_id: r["search_id"] as string,
          session_id: r["session_id"] as string,
          query: r["query"] as string,
          kind: r["kind"] as string,
          created_at: r["created_at"] as string,
          result_count: r["result_count"] as number,
        })),
      },
    };
  }

  async #listSessions(args: Args): Promise<Outcome> {
    checkKeys(args, ["limit"]);
    const limit = optInt(args, "limit", 1, MAX_LIST_LIMIT) || DEFAULT_LIST_LIMIT;
    const rows = this.store.listSessions(limit);
    return {
      payload: {
        count: rows.length,
        sessions: rows.map((r: Row) => ({
          session_id: r["session_id"] as string,
          started_at: r["started_at"] as string,
          server: r["server"] as string,
          version: r["version"] as string,
          search_count: r["search_count"] as number,
          fetch_count: r["fetch_count"] as number,
          current: r["session_id"] === this.sessionId,
        })),
      },
    };
  }
}
