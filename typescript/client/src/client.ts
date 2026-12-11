import { inspect } from "node:util";
import { create } from "@bufbuild/protobuf";
import { RateLimitSchema } from "./gen/lionsearch/v1/lionsearch_pb.js";
import type { FetchResult, RateLimit, SearchResponse } from "./gen/lionsearch/v1/lionsearch_pb.js";
import { LionSearchError } from "./errors.js";
import { fetchText } from "./fetch.js";
import { mapNews, mapWeb } from "./mapping.js";
import { NetGuard } from "./netguard.js";
import { Redactor } from "./redact.js";

export const VERSION = "0.1.0";
export const DEFAULT_BASE_URL = "https://api.search.brave.com/res/v1";
export const ENV_API_KEY = "BRAVE_SEARCH_API_KEY";
const MAX_QUERY_CHARS = 400;
const MAX_COUNT = { web: 20, news: 50 } as const;

const LANG_RE = /^[A-Za-z]{2}(-[A-Za-z]{2,4})?$/;
const REGION_RE = /^([A-Za-z]{2}|ALL)$/i;
const FRESHNESS_RE = /^(pd|pw|pm|py|\d{4}-\d{2}-\d{2}to\d{4}-\d{2}-\d{2})$/;

/** Holds a credential; never reveals it through toString/JSON/inspect. */
class Secret {
  readonly #value: string;
  constructor(value: string) {
    this.#value = value;
  }
  reveal(): string {
    return this.#value;
  }
  toString(): string {
    return "<secret>";
  }
  toJSON(): string {
    return "<secret>";
  }
  [inspect.custom](): string {
    return "<secret>";
  }
}

export interface ResponseMeta {
  /** Time spent waiting on the upstream, in milliseconds. */
  upstreamMs: number;
  rateLimit?: RateLimit;
}

export interface Result<T> {
  value: T;
  meta: ResponseMeta;
}

export interface LionSearchOptions {
  /** Falls back to the BRAVE_SEARCH_API_KEY environment variable. */
  apiKey?: string;
  baseUrl?: string;
  timeoutMs?: number;
  fetchTimeoutMs?: number;
  fetchMaxBytes?: number;
  /** Injectable fetch implementation for the Brave API (tests). */
  fetch?: typeof fetch;
  /** Disable the fetch address policy (tests/dev only). */
  allowPrivateNetworks?: boolean;
  /** Exact addresses exempted from the fetch address policy (tests/dev only). */
  allowAddresses?: Iterable<string>;
}

export interface SearchOptions {
  lang?: string;
  region?: string;
  count?: number;
}
export interface NewsOptions extends SearchOptions {
  freshness?: string;
}
export interface FetchTextOptions {
  maxChars?: number;
}

function rateLimitOf(headers: Headers): RateLimit | undefined {
  const rl = create(RateLimitSchema, {});
  let found = false;
  const pairs: [keyof Pick<RateLimit, "limit" | "remaining" | "reset" | "policy">, string][] = [
    ["limit", "x-ratelimit-limit"],
    ["remaining", "x-ratelimit-remaining"],
    ["reset", "x-ratelimit-reset"],
    ["policy", "x-ratelimit-policy"],
  ];
  for (const [field, header] of pairs) {
    const v = headers.get(header);
    if (v) {
      rl[field] = v;
      found = true;
    }
  }
  return found ? rl : undefined;
}

/** Brave web search, news search and URL fetch-to-text. */
export class LionSearch {
  readonly #key: Secret;
  readonly #redactor: Redactor;
  readonly #baseUrl: string;
  readonly #timeoutMs: number;
  readonly #fetchTimeoutMs: number;
  readonly #fetchMaxBytes: number;
  readonly #fetch: typeof fetch;
  readonly #guard: NetGuard;
  readonly #userAgent = `lionsearch/${VERSION}`;

  constructor(opts: LionSearchOptions = {}) {
    const key = opts.apiKey ?? process.env[ENV_API_KEY];
    if (!key) {
      throw new LionSearchError("invalid_args", `no Brave API key: pass apiKey or set ${ENV_API_KEY}`);
    }
    this.#key = new Secret(key);
    this.#redactor = new Redactor([key]);
    this.#baseUrl = (opts.baseUrl ?? DEFAULT_BASE_URL).replace(/\/+$/, "");
    this.#timeoutMs = opts.timeoutMs ?? 10_000;
    this.#fetchTimeoutMs = opts.fetchTimeoutMs ?? 15_000;
    this.#fetchMaxBytes = opts.fetchMaxBytes ?? 5 * 1024 * 1024;
    this.#fetch = opts.fetch ?? globalThis.fetch.bind(globalThis);
    this.#guard = new NetGuard({
      ...(opts.allowPrivateNetworks !== undefined && { allowPrivateNetworks: opts.allowPrivateNetworks }),
      ...(opts.allowAddresses !== undefined && { allowAddresses: opts.allowAddresses }),
    });
  }

  toString(): string {
    return `LionSearch(baseUrl=${this.#baseUrl}, apiKey=<secret>)`;
  }
  toJSON(): Record<string, string> {
    return { baseUrl: this.#baseUrl, apiKey: "<secret>" };
  }
  [inspect.custom](): string {
    return this.toString();
  }

  async search(q: string, opts: SearchOptions = {}): Promise<Result<SearchResponse>> {
    const params = buildParams("web", q, opts);
    const [body, meta] = await this.#get("/web/search", params);
    return { value: mapWeb(body), meta };
  }

  async searchNews(q: string, opts: NewsOptions = {}): Promise<Result<SearchResponse>> {
    const params = buildParams("news", q, opts, opts.freshness);
    const [body, meta] = await this.#get("/news/search", params);
    return { value: mapNews(body), meta };
  }

  async fetchText(url: string, opts: FetchTextOptions = {}): Promise<Result<FetchResult>> {
    const maxChars = opts.maxChars ?? 20_000;
    if (!Number.isInteger(maxChars) || maxChars < 1) {
      throw new LionSearchError("invalid_args", "max_chars must be at least 1");
    }
    const start = performance.now();
    try {
      const value = await fetchText(url, this.#guard, {
        maxChars,
        maxBytes: this.#fetchMaxBytes,
        timeoutMs: this.#fetchTimeoutMs,
        userAgent: this.#userAgent,
      });
      return { value, meta: { upstreamMs: Math.floor(performance.now() - start) } };
    } catch (e) {
      if (e instanceof LionSearchError) {
        throw new LionSearchError(e.kind, this.#redactor.redact(e.message), e.status);
      }
      throw e;
    }
  }

  async #get(path: string, params: Record<string, string>): Promise<[unknown, ResponseMeta]> {
    const url = new URL(`${this.#baseUrl}${path}`);
    for (const [k, v] of Object.entries(params)) url.searchParams.set(k, v);
    const start = performance.now();
    let resp: Response;
    try {
      resp = await this.#fetch(url, {
        method: "GET",
        headers: {
          Accept: "application/json",
          "X-Subscription-Token": this.#key.reveal(),
          "User-Agent": this.#userAgent,
        },
        signal: AbortSignal.timeout(this.#timeoutMs),
      });
    } catch (e) {
      const name = e instanceof Error ? e.name : "";
      if (name === "TimeoutError" || name === "AbortError") {
        throw new LionSearchError(
          "timeout",
          `Brave did not respond within ${this.#timeoutMs / 1000}s; try again`,
        );
      }
      throw new LionSearchError("upstream_error", `could not reach Brave Search (${name || "Error"})`);
    }
    const rateLimit = rateLimitOf(resp.headers);
    const meta: ResponseMeta = {
      upstreamMs: Math.floor(performance.now() - start),
      ...(rateLimit && { rateLimit }),
    };
    const status = resp.status;
    if (status === 429) {
      const reset = resp.headers.get("x-ratelimit-reset");
      const hint = reset ? ` (quota resets in ${reset}s)` : "";
      throw new LionSearchError("rate_limited", `Brave rate limit or quota reached${hint}; wait before retrying`, status);
    }
    if (status === 401 || status === 403) {
      throw new LionSearchError(
        "upstream_error",
        `Brave rejected the API key (HTTP ${status}); check BRAVE_SEARCH_API_KEY and plan`,
        status,
      );
    }
    if (status === 400 || status === 422) {
      throw new LionSearchError("invalid_args", `Brave rejected the request parameters (HTTP ${status})`, status);
    }
    if (status >= 400) throw new LionSearchError("upstream_error", `Brave returned HTTP ${status}`, status);
    try {
      return [(await resp.json()) as unknown, meta];
    } catch {
      throw new LionSearchError("upstream_error", "Brave returned a non-JSON response");
    }
  }
}

function buildParams(
  kind: "web" | "news",
  q: string,
  opts: SearchOptions,
  freshness?: string,
): Record<string, string> {
  if (typeof q !== "string" || q.trim() === "") {
    throw new LionSearchError("invalid_args", "q must be a non-empty string");
  }
  if ([...q].length > MAX_QUERY_CHARS) {
    throw new LionSearchError("invalid_args", `q must be at most ${MAX_QUERY_CHARS} characters`);
  }
  const params: Record<string, string> = { q };
  if (opts.lang !== undefined) {
    if (!LANG_RE.test(opts.lang)) {
      throw new LionSearchError("invalid_args", `lang '${opts.lang}' is not a language code like 'en'`);
    }
    params["search_lang"] = opts.lang.toLowerCase();
  }
  if (opts.region !== undefined) {
    if (!REGION_RE.test(opts.region)) {
      throw new LionSearchError("invalid_args", `region '${opts.region}' is not a 2-letter country code like 'US'`);
    }
    params["country"] = opts.region.toUpperCase();
  }
  if (opts.count !== undefined) {
    const limit = MAX_COUNT[kind];
    if (!Number.isInteger(opts.count) || opts.count < 1 || opts.count > limit) {
      throw new LionSearchError("invalid_args", `count must be an integer from 1 to ${limit}`);
    }
    params["count"] = String(opts.count);
  }
  if (freshness !== undefined) {
    if (!FRESHNESS_RE.test(freshness)) {
      throw new LionSearchError(
        "invalid_args",
        "freshness must be pd, pw, pm, py or a range like 2026-01-01to2026-01-31",
      );
    }
    params["freshness"] = freshness;
  }
  return params;
}
