from __future__ import annotations

import json
from pathlib import Path

import pytest
from lionsearch import html_to_text, map_news, map_web, to_canonical_json

ROOT = Path(__file__).resolve().parents[3] / "conformance"
SEARCH = sorted((ROOT / "search").glob("*.input.json"))
HTML = sorted((ROOT / "html").glob("*.html"))


def test_fixtures_exist() -> None:
    assert len(SEARCH) >= 8 and len(HTML) >= 3


@pytest.mark.parametrize("path", SEARCH, ids=lambda p: p.name)
def test_search_mapping(path: Path) -> None:
    body = json.loads(path.read_text(encoding="utf-8"))
    mapper = map_web if path.name.startswith("web-") else map_news
    expected_path = path.with_name(path.name.replace(".input.json", ".expected.json"))
    expected_text = expected_path.read_text(encoding="utf-8").rstrip("\n")
    actual = to_canonical_json(mapper(body))
    assert actual == expected_text  # byte-identical canonical form
    assert json.loads(actual) == json.loads(expected_text)


@pytest.mark.parametrize("path", HTML, ids=lambda p: p.name)
def test_html_extraction(path: Path) -> None:
    title, text = html_to_text(path.read_text(encoding="utf-8"))
    expected = json.loads(path.with_suffix(".expected.json").read_text(encoding="utf-8"))
    assert {"title": title, "text": text} == expected
