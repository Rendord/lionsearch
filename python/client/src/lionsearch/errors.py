"""Error type shared by every lionsearch entry point."""

from __future__ import annotations

from typing import Literal, get_args

ErrorKind = Literal["rate_limited", "upstream_error", "timeout", "invalid_args", "fetch_blocked"]
ERROR_KINDS: tuple[str, ...] = get_args(ErrorKind)


class LionSearchError(Exception):
    """A failure with a stable, machine-readable ``kind`` and an actionable message.

    Messages never contain the API key.
    """

    def __init__(self, kind: ErrorKind, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.kind: ErrorKind = kind
        self.message = message
        self.status = status

    def __str__(self) -> str:
        return f"{self.kind}: {self.message}"
