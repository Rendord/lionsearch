"""Structured JSON logging to stderr. Nothing in this module touches stdout."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from typing import Any, TextIO

from lionsearch.redact import Redactor

from lionsearch_mcp.config import LOG_LEVELS


def now_iso() -> str:
    """UTC timestamp with millisecond precision: 2026-01-31T12:34:56.789Z."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


class Logger:
    def __init__(
        self,
        session_id: str,
        redactor: Redactor,
        level: str = "info",
        stream: TextIO | None = None,
    ) -> None:
        self.session_id = session_id
        self._redactor = redactor
        self._threshold = LOG_LEVELS.index(level if level in LOG_LEVELS else "info")
        self._stream = stream

    def log(self, level: str, event: str, **fields: Any) -> None:
        if LOG_LEVELS.index(level) < self._threshold:
            return
        record: dict[str, Any] = {
            "ts": now_iso(),
            "level": level,
            "session_id": self.session_id,
            "call_id": fields.pop("call_id", None),
            "tool": fields.pop("tool", None),
            "event": event,
            "duration_ms": fields.pop("duration_ms", None),
        }
        record.update(fields)
        line = self._redactor.redact(json.dumps(record, ensure_ascii=False, default=str))
        print(line, file=self._stream or sys.stderr, flush=True)

    def debug(self, event: str, **f: Any) -> None:
        self.log("debug", event, **f)

    def info(self, event: str, **f: Any) -> None:
        self.log("info", event, **f)

    def warn(self, event: str, **f: Any) -> None:
        self.log("warn", event, **f)

    def error(self, event: str, **f: Any) -> None:
        self.log("error", event, **f)
