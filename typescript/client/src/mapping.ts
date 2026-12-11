/**
 * Anti-corruption layer: raw Brave JSON -> lionsearch.v1 messages.
 * Brave payloads are untrusted and loosely typed; anything missing or of an
 * unexpected type is dropped rather than throwing.
 */
import { create } from "@bufbuild/protobuf";
import { SearchKind, SearchResponseSchema, SearchResultSchema } from "./gen/lionsearch/v1/lionsearch_pb.js";
import type { SearchResponse, SearchResult } from "./gen/lionsearch/v1/lionsearch_pb.js";
import { cleanText } from "./text.js";

type Obj = Record<string, unknown>;

const isObj = (v: unknown): v is Obj => v !== null && typeof v === "object" && !Array.isArray(v);
const obj = (v: unknown): Obj => (isObj(v) ? v : {});
const str = (v: unknown): string | undefined => (typeof v === "string" && v !== "" ? v : undefined);
const clean = (v: unknown): string => (typeof v === "string" ? cleanText(v) : "");

function mapResult(raw: unknown, kind: SearchKind): SearchResult | undefined {
  const r = obj(raw);
  const url = str(r["url"]);
  if (url === undefined) return undefined;
  const out = create(SearchResultSchema, {
    title: clean(r["title"]),
    url,
    snippet: clean(r["description"]),
  });
  out.age = str(r["age"]);
  out.pageAge = str(r["page_age"]);
  out.hostname = str(obj(r["meta_url"])["hostname"]);
  out.language = str(r["language"]);
  const extras = r["extra_snippets"];
  if (Array.isArray(extras)) {
    for (const e of extras) {
      const c = clean(e);
      if (c !== "") out.extraSnippets.push(c);
    }
  }
  out.thumbnailUrl = str(obj(r["thumbnail"])["src"]);
  if (kind === SearchKind.NEWS) {
    const source = str(r["source"]);
    if (source !== undefined) out.source = cleanText(source);
    if (typeof r["breaking"] === "boolean") out.breaking = r["breaking"];
  }
  return out;
}

function mapResponse(body: unknown, results: unknown, kind: SearchKind): SearchResponse {
  const q = obj(obj(body)["query"]);
  const original = q["original"];
  const resp = create(SearchResponseSchema, {
    kind,
    query: typeof original === "string" ? original : "",
    moreResultsAvailable: q["more_results_available"] === true,
  });
  const altered = str(q["altered"]);
  if (altered !== undefined && altered !== resp.query) resp.alteredQuery = altered;
  if (Array.isArray(results)) {
    for (const raw of results) {
      const mapped = mapResult(raw, kind);
      if (mapped) resp.results.push(mapped);
    }
  }
  return resp;
}

export function mapWeb(body: unknown): SearchResponse {
  return mapResponse(body, obj(obj(body)["web"])["results"], SearchKind.WEB);
}

export function mapNews(body: unknown): SearchResponse {
  return mapResponse(body, obj(body)["results"], SearchKind.NEWS);
}
