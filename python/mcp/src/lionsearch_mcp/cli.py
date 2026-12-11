"""``lionsearch-mcp`` command line: serve (default) and stats."""

from __future__ import annotations

import argparse
import contextlib
import sys

import anyio
from lionsearch import LionSearchError

from lionsearch_mcp.config import default_db_path, load_dotenv


def _stats(args: argparse.Namespace) -> int:
    from lionsearch_mcp.db import connect
    from lionsearch_mcp.stats import compute_stats, render

    path = args.db or default_db_path()
    try:
        conn = connect(path, read_only=True)
    except Exception as e:
        print(f"lionsearch-mcp: cannot open database {path}: {e}", file=sys.stderr)
        return 1
    try:
        result = compute_stats(
            conn,
            since=args.since,
            loop_threshold=args.loop_threshold,
            loop_window=args.loop_window,
        )
    except LionSearchError as e:
        print(f"lionsearch-mcp: {e.message}", file=sys.stderr)
        return 2
    finally:
        conn.close()
    print(render(result))
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="lionsearch-mcp", description=__doc__)
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="run the MCP server on stdio (default)")
    st = sub.add_parser("stats", help="usage, latency, quota and loop report from the audit log")
    st.add_argument("--since", help="window such as 30m, 24h, 7d, or an ISO-8601 time")
    st.add_argument("--db", help="database path (default: LIONSEARCH_DB_PATH or user data dir)")
    st.add_argument("--loop-threshold", type=int, default=3, help="repeats that count as a loop")
    st.add_argument("--loop-window", default="10m", help="loop window duration (default 10m)")
    args = parser.parse_args(argv)

    load_dotenv()
    if args.command == "stats":
        raise SystemExit(_stats(args))
    from lionsearch_mcp.server import serve

    with contextlib.suppress(KeyboardInterrupt):
        anyio.run(serve)


if __name__ == "__main__":
    main()
