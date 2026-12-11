/** Fetch a URL and reduce it to plain text, with SSRF protections. */
import http from "node:http";
import https from "node:https";
import zlib from "node:zlib";
import { TextDecoder } from "node:util";
import type { IncomingMessage } from "node:http";
import { create } from "@bufbuild/protobuf";
import { FetchResultSchema } from "./gen/lionsearch/v1/lionsearch_pb.js";
import type { FetchResult } from "./gen/lionsearch/v1/lionsearch_pb.js";
import { LionSearchError } from "./errors.js";
import { NetGuard } from "./netguard.js";
import { htmlToText } from "./text.js";

export const MAX_REDIRECTS = 5;
const HTML_TYPES = ["text/html", "application/xhtml+xml"];

export interface FetchOptions {
  maxChars: number;
  maxBytes: number;
  timeoutMs: number;
  userAgent: string;
}

function charsetOf(contentType: string): string {
  for (const part of contentType.split(";").slice(1)) {
    const [k, ...v] = part.split("=");
    if (k?.trim().toLowerCase() === "charset") {
      return v.join("=").trim().replace(/^["']|["']$/g, "") || "utf-8";
    }
  }
  return "utf-8";
}

function decode(body: Buffer, contentType: string): string {
  let decoder: TextDecoder;
  try {
    decoder = new TextDecoder(charsetOf(contentType), { fatal: false, ignoreBOM: true });
  } catch {
    decoder = new TextDecoder("utf-8", { fatal: false, ignoreBOM: true });
  }
  return decoder.decode(body).replace(/^\ufeff/, "");
}


function request(url: URL, guard: NetGuard, opts: FetchOptions, signal: AbortSignal): Promise<IncomingMessage> {
  return new Promise((resolve, reject) => {
    const lib = url.protocol === "https:" ? https : http;
    const req = lib.request(
      url,
      {
        method: "GET",
        lookup: guard.lookup as never,
        signal,
        headers: {
          "User-Agent": opts.userAgent,
          Accept: "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.1",
          "Accept-Encoding": "gzip, deflate",
        },
        agent: false,
      },
      resolve,
    );
    req.on("error", reject);
    req.end();
  });
}

async function readBody(res: IncomingMessage, maxBytes: number): Promise<Buffer> {
  const enc = String(res.headers["content-encoding"] ?? "").trim().toLowerCase();
  let stream: NodeJS.ReadableStream = res;
  if (enc === "gzip" || enc === "x-gzip") stream = res.pipe(zlib.createGunzip());
  else if (enc === "deflate") stream = res.pipe(zlib.createInflate());
  else if (enc !== "" && enc !== "identity") {
    res.destroy();
    throw new LionSearchError("fetch_blocked", `unsupported content-encoding '${enc}'`);
  }
  const chunks: Buffer[] = [];
  let total = 0;
  try {
    for await (const chunk of stream) {
      const b = chunk as Buffer;
      total += b.length;
      if (total > maxBytes) {
        res.destroy();
        throw new LionSearchError("fetch_blocked", `response is larger than ${maxBytes} bytes`);
      }
      chunks.push(b);
    }
  } catch (e) {
    if (e instanceof LionSearchError) throw e;
    throw new LionSearchError("upstream_error", "response body could not be read");
  }
  return Buffer.concat(chunks);
}

function isTimeout(e: unknown): boolean {
  if (!(e instanceof Error)) return false;
  const code = (e as NodeJS.ErrnoException).code;
  return e.name === "TimeoutError" || e.name === "AbortError" || code === "ETIMEDOUT" || code === "ABORT_ERR";
}

export async function fetchText(url: string, guard: NetGuard, opts: FetchOptions): Promise<FetchResult> {
  const signal = AbortSignal.timeout(opts.timeoutMs);
  let current = url;
  for (let hop = 0; hop <= MAX_REDIRECTS; hop++) {
    const target = guard.checkUrl(current);
    let res: IncomingMessage;
    try {
      res = await request(target, guard, opts, signal);
    } catch (e) {
      if (e instanceof LionSearchError) throw e;
      if (isTimeout(e)) throw new LionSearchError("timeout", `timed out fetching ${current}`);
      const name = e instanceof Error ? ((e as NodeJS.ErrnoException).code ?? e.name) : "Error";
      throw new LionSearchError("upstream_error", `could not fetch ${current}: ${name}`);
    }
    const status = res.statusCode ?? 0;
    if ([301, 302, 303, 307, 308].includes(status)) {
      res.resume();
      const location = res.headers.location;
      if (!location) throw new LionSearchError("upstream_error", "redirect without Location header");
      current = new URL(location, current).toString();
      continue;
    }
    try {
      return await finish(res, url, current, status, opts);
    } catch (e) {
      if (e instanceof LionSearchError) throw e;
      if (isTimeout(e)) throw new LionSearchError("timeout", `timed out fetching ${current}`);
      throw e;
    }
  }
  throw new LionSearchError("fetch_blocked", `too many redirects (more than ${MAX_REDIRECTS})`);
}

async function finish(
  res: IncomingMessage,
  url: string,
  finalUrl: string,
  status: number,
  opts: FetchOptions,
): Promise<FetchResult> {
  if (status === 429) {
    res.resume();
    throw new LionSearchError("rate_limited", `${finalUrl} returned HTTP 429`, status);
  }
  if (status === 401 || status === 403 || status === 451) {
    res.resume();
    throw new LionSearchError("fetch_blocked", `${finalUrl} refused access (HTTP ${status})`, status);
  }
  if (status >= 400) {
    res.resume();
    throw new LionSearchError("upstream_error", `${finalUrl} returned HTTP ${status}`, status);
  }
  const ctype = String(res.headers["content-type"] ?? "");
  const baseType = ctype.split(";")[0]?.trim().toLowerCase() ?? "";
  if (!(baseType.startsWith("text/") || HTML_TYPES.includes(baseType))) {
    res.resume();
    throw new LionSearchError(
      "fetch_blocked",
      `unsupported content type '${baseType || "unknown"}'; only text/* is read`,
    );
  }
  const declared = String(res.headers["content-length"] ?? "");
  const hasEncoding = !!res.headers["content-encoding"];
  if (!hasEncoding && /^\d+$/.test(declared) && Number(declared) > opts.maxBytes) {
    res.resume();
    throw new LionSearchError("fetch_blocked", `response is larger than ${opts.maxBytes} bytes`);
  }
  const decoded = decode(await readBody(res, opts.maxBytes), ctype);
  let title: string | null = null;
  let text: string;
  if (HTML_TYPES.includes(baseType)) ({ title, text } = htmlToText(decoded));
  else text = decoded.replace(/^[ \t\n\f\v\r]+|[ \t\n\f\v\r]+$/g, "");
  // Length is measured in Unicode code points, like Python's len().
  const points = Array.from(text);
  const out = create(FetchResultSchema, {
    url,
    finalUrl,
    status,
    contentType: baseType,
    text: points.slice(0, opts.maxChars).join(""),
    truncated: points.length > opts.maxChars,
    originalLength: points.length,
  });
  if (title) out.title = title;
  return out;
}

