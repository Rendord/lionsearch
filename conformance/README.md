# Conformance fixtures

Both clients (Python and TypeScript) must map every input here to the expected
output **exactly**.

## `search/`

`<kind>-<name>.input.json` is a raw Brave response body (hand-built, shaped like
the real API). `<kind>-<name>.expected.json` is the canonical proto3 JSON of the
`lionsearch.v1.SearchResponse` the client must produce. `<kind>` is `web` or
`news` and selects the mapper.

Comparison is on parsed JSON (object key order is irrelevant); the canonical
string form (sorted keys, compact, UTF-8) must also be byte-identical across
languages and is checked via `*.expected.json` being stored in that form.

## `html/`

`<name>.html` → `<name>.expected.json` containing `{"title": ..., "text": ...}`
(`title` is `null` when absent) for the shared HTML-to-text extractor.

## Adding a case

Add the input, write the expected output by hand or regenerate with
`uv run python scripts/regen_conformance.py` (then review the diff), and both
test suites pick it up automatically.
