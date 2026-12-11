"""Environment handling: .env loading, database path, log level."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "lionsearch"
LOG_LEVELS = ("debug", "info", "warn", "error")


def load_dotenv(path: Path | None = None) -> None:
    """Load KEY=VALUE lines from ``.env`` in the working directory.

    Existing environment variables win. Only meant for development.
    """
    p = path or Path.cwd() / ".env"
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value


def default_db_path() -> Path:
    """Platform user-data directory, overridable with LIONSEARCH_DB_PATH."""
    override = os.environ.get("LIONSEARCH_DB_PATH")
    if override:
        return Path(override).expanduser()
    home = Path.home()
    if sys.platform == "darwin":
        base = home / "Library" / "Application Support"
    elif sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or home / ".local" / "share")
    return base / APP_NAME / "lionsearch.sqlite"


def log_level() -> str:
    level = os.environ.get("LIONSEARCH_LOG_LEVEL", "info").strip().lower()
    return level if level in LOG_LEVELS else "info"
