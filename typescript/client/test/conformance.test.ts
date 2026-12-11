import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";
import { SearchResponseSchema, htmlToText, mapNews, mapWeb, toCanonicalJson } from "../src/index.js";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "../../../conformance");
const read = (p: string) => readFileSync(p, "utf-8");
const searchCases = readdirSync(join(ROOT, "search")).filter((f) => f.endsWith(".input.json")).sort();
const htmlCases = readdirSync(join(ROOT, "html")).filter((f) => f.endsWith(".html")).sort();

describe("conformance", () => {
  it("has fixtures", () => {
    expect(searchCases.length).toBeGreaterThanOrEqual(8);
    expect(htmlCases.length).toBeGreaterThanOrEqual(3);
  });

  it.each(searchCases)("search mapping: %s", (name) => {
    const body: unknown = JSON.parse(read(join(ROOT, "search", name)));
    const mapper = name.startsWith("web-") ? mapWeb : mapNews;
    const expected = read(join(ROOT, "search", name.replace(".input.json", ".expected.json"))).replace(/\n$/, "");
    const actual = toCanonicalJson(SearchResponseSchema, mapper(body));
    expect(actual).toBe(expected); // byte-identical canonical form
    expect(JSON.parse(actual)).toEqual(JSON.parse(expected));
  });

  it.each(htmlCases)("html extraction: %s", (name) => {
    const { title, text } = htmlToText(read(join(ROOT, "html", name)));
    const expected = JSON.parse(read(join(ROOT, "html", name.replace(".html", ".expected.json"))));
    expect({ title, text }).toEqual(expected);
  });
});
