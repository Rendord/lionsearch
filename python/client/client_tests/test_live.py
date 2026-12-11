"""Opt-in smoke test against the real Brave API. Skipped unless BRAVE_SEARCH_API_KEY is set."""

from __future__ import annotations

import os

import pytest
from lionsearch import LionSearch

pytestmark = pytest.mark.skipif(
    not os.environ.get("BRAVE_SEARCH_API_KEY"), reason="BRAVE_SEARCH_API_KEY not set"
)


async def test_live_web_and_news_search() -> None:
    async with LionSearch() as c:
        web = await c.search("python programming language", count=3)
        news = await c.search_news("technology", count=3, freshness="pw")
    assert web.value.results
    assert news.value.query == "technology"
