"""Canonical JSON for proto messages: proto3 JSON, sorted keys, compact, UTF-8."""

from __future__ import annotations

import json
from typing import Any, TypeVar

from google.protobuf import json_format
from google.protobuf.message import Message

M = TypeVar("M", bound=Message)


def to_dict(msg: Message) -> dict[str, Any]:
    return json_format.MessageToDict(msg)


def to_canonical_json(msg: Message) -> str:
    return json.dumps(to_dict(msg), sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def from_canonical_json(cls: type[M], text: str) -> M:
    msg = cls()
    json_format.Parse(text, msg)
    return msg
