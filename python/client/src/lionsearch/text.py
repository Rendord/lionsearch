"""Text clean-up shared by search mapping and page extraction.

The algorithms here are deliberately simple and are mirrored line-for-line in
the TypeScript client so both produce identical output (see ``conformance/``).
"""

from __future__ import annotations

import re

_SPACE_RUN = re.compile(r"[ \t\f\v\r\u00a0]+")
_ENTITY = re.compile(r"&(#x[0-9a-fA-F]+|#[0-9]+|amp|lt|gt|quot|apos|nbsp);")
_TAG = re.compile(r"</?[A-Za-z][^>]*>|<[!?][^>]*>")
_NAMED = {"amp": "&", "lt": "<", "gt": ">", "quot": '"', "apos": "'", "nbsp": "\u00a0"}

_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_DROP_BLOCKS = re.compile(
    r"<(script|style|noscript|template|svg|head|iframe|title)\b[^>]*>.*?</\1\s*>",
    re.DOTALL | re.IGNORECASE,
)
_TITLE = re.compile(r"<title\b[^>]*>(.*?)</title\s*>", re.DOTALL | re.IGNORECASE)
_BLOCK_TAG = re.compile(
    r"</?(?:p|div|br|hr|li|ul|ol|dl|dt|dd|h[1-6]|tr|table|section|article|aside|header|footer"
    r"|nav|main|pre|blockquote|form|figure|figcaption)\b[^>]*>",
    re.IGNORECASE,
)
_CELL_TAG = re.compile(r"</?(?:td|th)\b[^>]*>", re.IGNORECASE)
_LINE_EDGE = re.compile(r"^ +| +$")
_BLANK_RUN = re.compile(r"\n{3,}")
_OUTER = re.compile(r"^[ \n]+|[ \n]+$")


def decode_entities(text: str) -> str:
    """Decode the handful of entities Brave and typical pages use."""

    def sub(m: re.Match[str]) -> str:
        body = m.group(1)
        if body.startswith("#x"):
            code = int(body[2:], 16)
        elif body.startswith("#"):
            code = int(body[1:])
        else:
            return _NAMED[body]
        if code > 0x10FFFF or 0xD800 <= code <= 0xDFFF or code == 0:
            return m.group(0)
        return chr(code)

    return _ENTITY.sub(sub, text)


def clean_text(text: str) -> str:
    """Strip markup, decode entities, collapse whitespace to single spaces."""
    text = _TAG.sub("", text)
    text = decode_entities(text)
    text = re.sub(r"[ \t\n\f\v\r\u00a0]+", " ", text)
    return _OUTER.sub("", text)


def html_to_text(html: str) -> tuple[str | None, str]:
    """Return ``(title, text)`` for an HTML document."""
    m = _TITLE.search(html)
    title = (clean_text(m.group(1)) or None) if m else None
    html = _COMMENT.sub("", html)
    html = _DROP_BLOCKS.sub("", html)
    html = _CELL_TAG.sub(" ", html)
    html = _BLOCK_TAG.sub("\n", html)
    html = _TAG.sub("", html)
    html = decode_entities(html)
    html = _SPACE_RUN.sub(" ", html)
    lines = [_LINE_EDGE.sub("", line) for line in html.split("\n")]
    text = _BLANK_RUN.sub("\n\n", "\n".join(lines))
    return title, _OUTER.sub("", text)
