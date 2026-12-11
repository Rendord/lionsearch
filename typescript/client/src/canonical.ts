import {
  fromJson,
  toJson,
  type DescMessage,
  type JsonValue,
  type MessageShape,
} from "@bufbuild/protobuf";

function sortKeys(value: JsonValue): JsonValue {
  if (Array.isArray(value)) return value.map(sortKeys);
  if (value !== null && typeof value === "object") {
    const out: { [k: string]: JsonValue } = {};
    for (const k of Object.keys(value).sort()) {
      const v = (value as { [k: string]: JsonValue })[k];
      if (v !== undefined) out[k] = sortKeys(v);
    }
    return out;
  }
  return value;
}

/** proto3 JSON as a plain object. */
export function toDict<D extends DescMessage>(schema: D, msg: MessageShape<D>): JsonValue {
  return toJson(schema, msg) as JsonValue;
}

/** Canonical JSON: proto3 JSON, sorted keys, compact, UTF-8. */
export function toCanonicalJson<D extends DescMessage>(schema: D, msg: MessageShape<D>): string {
  return JSON.stringify(sortKeys(toJson(schema, msg) as JsonValue));
}

export function fromCanonicalJson<D extends DescMessage>(schema: D, text: string): MessageShape<D> {
  return fromJson(schema, JSON.parse(text) as JsonValue);
}

/** Stringify any JSON value with sorted keys (used for tool output). */
export function stableStringify(value: JsonValue, indent?: number): string {
  return JSON.stringify(sortKeys(value), null, indent);
}
