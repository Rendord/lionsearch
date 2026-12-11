"""Scrubbing of credentials from anything that might be logged or stored."""

from __future__ import annotations

import re

REDACTED = "[REDACTED]"

# `X-Subscription-Token: abc`, `"x-subscription-token": "abc"`, `x-subscription-token=abc`
_HEADER_RE = re.compile(
    r"""(x-subscription-token["']?\s*[:=]\s*["']?)([^\s"',}&]+)""",
    re.IGNORECASE,
)
# Minimum length for a secret to be scrubbed by value; protects against
# redacting every occurrence of a one-letter placeholder.
_MIN_SECRET_LEN = 4


class Redactor:
    """Removes known secret values and ``X-Subscription-Token`` header values."""

    def __init__(self, secrets: list[str] | None = None) -> None:
        self._secrets: list[str] = []
        for s in secrets or []:
            self.add(s)

    def add(self, secret: str | None) -> None:
        if secret and len(secret) >= _MIN_SECRET_LEN and secret not in self._secrets:
            self._secrets.append(secret)
            self._secrets.sort(key=len, reverse=True)

    def redact(self, text: str) -> str:
        text = _HEADER_RE.sub(lambda m: m.group(1) + REDACTED, text)
        for secret in self._secrets:
            text = text.replace(secret, REDACTED)
        return text

    def __repr__(self) -> str:
        return f"Redactor(secrets={len(self._secrets)})"
