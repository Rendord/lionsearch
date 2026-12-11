#!/usr/bin/env python3
"""Regenerate conformance/*.expected.json from the Python client, then review the diff.

The TypeScript client is checked against these files independently, so the pair
of implementations still cross-validate each other.
"""
import json
from pathlib import Path

from lionsearch import html_to_text, map_news, map_web, to_canonical_json

root = Path(__file__).resolve().parent.parent / "conformance"

for inp in sorted((root / "search").glob("*.input.json")):
    body = json.loads(inp.read_text(encoding="utf-8"))
    mapper = map_web if inp.name.startswith("web-") else map_news
    out = inp.with_name(inp.name.replace(".input.json", ".expected.json"))
    out.write_text(to_canonical_json(mapper(body)) + "\n", encoding="utf-8")

for page in sorted((root / "html").glob("*.html")):
    title, text = html_to_text(page.read_text(encoding="utf-8"))
    out = page.with_suffix(".expected.json")
    out.write_text(
        json.dumps({"text": text, "title": title}, sort_keys=True, ensure_ascii=False,
                   separators=(",", ":")) + "\n",
        encoding="utf-8",
    )
