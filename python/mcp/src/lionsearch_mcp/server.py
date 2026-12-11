"""MCP wiring (stdio) and process lifecycle."""

from __future__ import annotations

import os
import sys
from typing import Any

import anyio
import mcp.types as types
from lionsearch import LionSearch, LionSearchError, Redactor
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from lionsearch_mcp import __version__
from lionsearch_mcp._tools import TOOLS
from lionsearch_mcp.app import App, new_id
from lionsearch_mcp.config import default_db_path, log_level
from lionsearch_mcp.db import Store, connect
from lionsearch_mcp.logs import Logger


def build_app() -> App:
    """Create the app from the environment. Exits with a clear message if misconfigured."""
    api_key = os.environ.get("BRAVE_SEARCH_API_KEY", "").strip()
    if not api_key:
        print(
            "lionsearch-mcp: BRAVE_SEARCH_API_KEY is not set. Set it in the MCP server's env "
            "block or launch through scripts/with-keychain-key.",
            file=sys.stderr,
        )
        raise SystemExit(2)
    redactor = Redactor([api_key])
    session_id = new_id("sess")
    logger = Logger(session_id, redactor, log_level())
    kwargs: dict[str, Any] = {}
    base_url = os.environ.get("LIONSEARCH_BRAVE_BASE_URL")
    if base_url:
        kwargs["base_url"] = base_url
    if os.environ.get("LIONSEARCH_UNSAFE_ALLOW_PRIVATE_NETWORKS") == "1":
        # Test hook only; see docs/decisions.md.
        kwargs["allow_private_networks"] = True
        logger.warn("unsafe_private_networks_enabled")
    client = LionSearch(api_key, **kwargs)
    store = Store(connect(default_db_path()), redactor)
    app = App(client=client, store=store, logger=logger, redactor=redactor, session_id=session_id)
    app.start_session()
    return app


def create_server(app: App) -> Server[Any, Any]:
    server: Server[Any, Any] = Server("lionsearch", version=__version__)

    @server.list_tools()  # type: ignore[no-untyped-call,untyped-decorator]
    async def list_tools() -> list[types.Tool]:
        return [
            types.Tool(name=t["name"], description=t["description"], inputSchema=t["inputSchema"])
            for t in TOOLS
        ]

    @server.call_tool(validate_input=False)  # type: ignore[untyped-decorator]
    async def call_tool(name: str, arguments: dict[str, Any] | None) -> types.CallToolResult:
        result = await app.call(name, arguments)
        return types.CallToolResult(
            content=[types.TextContent(type="text", text=result.text)], isError=result.is_error
        )

    return server


async def serve() -> None:
    app = build_app()
    server = create_server(app)
    app.logger.info("server_ready")
    # The protocol owns the real stdout. Anything else that prints goes to stderr.
    real_stdout = sys.stdout
    sys.stdout = sys.stderr
    try:
        async with stdio_server(stdout=anyio.wrap_file(real_stdout)) as (read, write):
            await server.run(read, write, server.create_initialization_options())
    finally:
        sys.stdout = real_stdout
        app.logger.info("session_end")
        await app.client.aclose()
        app.store.close()


__all__ = ["LionSearchError", "build_app", "create_server", "serve"]
