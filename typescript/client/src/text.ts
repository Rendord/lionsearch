/**
 * Text clean-up shared by search mapping and page extraction.
 * Mirrors the Python client line for line so both produce identical output
 * (see conformance/).
 */

const SPACE_RUN = /[ \t\f\v\r\u00a0]+/g;
const ENTITY = /&(#x[0-9a-fA-F]+|#[0-9]+|amp|lt|gt|quot|apos|nbsp);/g;
const TAG = /<\/?[A-Za-z][^>]*>|<[!?][^>]*>/g;
const NAMED: Record<string, string> = {
  amp: "&",
  lt: "<",
  gt: ">",
  quot: '"',
  apos: "'",
  nbsp: "\u00a0",
};

const COMMENT = /<!--.*?-->/gs;
const DROP_BLOCKS = /<(script|style|noscript|template|svg|head|iframe|title)\b[^>]*>.*?<\/\1\s*>/gis;
const TITLE = /<title\b[^>]*>(.*?)<\/title\s*>/is;
const BLOCK_TAG =
  /<\/?(?:p|div|br|hr|li|ul|ol|dl|dt|dd|h[1-6]|tr|table|section|article|aside|header|footer|nav|main|pre|blockquote|form|figure|figcaption)\b[^>]*>/gi;
const CELL_TAG = /<\/?(?:td|th)\b[^>]*>/gi;
const LINE_EDGE = /^ +| +$/g;
const BLANK_RUN = /\n{3,}/g;
const OUTER = /^[ \n]+|[ \n]+$/g;
const ALL_SPACE = /[ \t\n\f\v\r\u00a0]+/g;

export function decodeEntities(text: string): string {
  return text.replace(ENTITY, (whole: string, body: string) => {
    let code: number;
    if (body.startsWith("#x")) code = parseInt(body.slice(2), 16);
    else if (body.startsWith("#")) code = parseInt(body.slice(1), 10);
    else return NAMED[body] ?? whole;
    if (!(code <= 0x10ffff) || (code >= 0xd800 && code <= 0xdfff) || code === 0) return whole;
    return String.fromCodePoint(code);
  });
}

/** Strip markup, decode entities, collapse whitespace to single spaces. */
export function cleanText(text: string): string {
  let out = text.replace(TAG, "");
  out = decodeEntities(out);
  out = out.replace(ALL_SPACE, " ");
  return out.replace(OUTER, "");
}

export interface ExtractedPage {
  title: string | null;
  text: string;
}

/** Reduce an HTML document to `{title, text}`. */
export function htmlToText(input: string): ExtractedPage {
  const m = TITLE.exec(input);
  const title = m ? cleanText(m[1] ?? "") || null : null;
  let html = input.replace(COMMENT, "");
  html = html.replace(DROP_BLOCKS, "");
  html = html.replace(CELL_TAG, " ");
  html = html.replace(BLOCK_TAG, "\n");
  html = html.replace(TAG, "");
  html = decodeEntities(html);
  html = html.replace(SPACE_RUN, " ");
  const lines = html.split("\n").map((line) => line.replace(LINE_EDGE, ""));
  const text = lines.join("\n").replace(BLANK_RUN, "\n\n");
  return { title, text: text.replace(OUTER, "") };
}
