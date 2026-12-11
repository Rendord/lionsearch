export * from "./gen/lionsearch/v1/lionsearch_pb.js";
export { LionSearch, VERSION, DEFAULT_BASE_URL, ENV_API_KEY } from "./client.js";
export type {
  FetchTextOptions,
  LionSearchOptions,
  NewsOptions,
  ResponseMeta,
  Result,
  SearchOptions,
} from "./client.js";
export { ERROR_KINDS, LionSearchError } from "./errors.js";
export type { ErrorKind } from "./errors.js";
export { mapNews, mapWeb } from "./mapping.js";
export { Redactor } from "./redact.js";
export { htmlToText, cleanText } from "./text.js";
export type { ExtractedPage } from "./text.js";
export { toCanonicalJson, fromCanonicalJson, toDict, stableStringify } from "./canonical.js";
export { isPublicAddress } from "./netguard.js";
