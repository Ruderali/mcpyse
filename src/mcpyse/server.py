"""Serve a :class:`~mcpyse.toolkit.Toolkit` over MCP using the official ``mcp`` SDK.

Requires the ``mcp`` extra (``pip install "mcpyse[mcp]"``, Python 3.10+).
"""

from __future__ import annotations

import inspect
import json
from typing import Any, Optional

from mcpyse._version import __version__
from mcpyse.exceptions import ConfigurationError
from mcpyse.toolkit import Toolkit

METADATA_URI = "mcpyse://server/metadata"


def _require_mcp() -> Any:
    try:
        import mcp.types as types
        from mcp.server.lowlevel import Server
    except ImportError as exc:  # pragma: no cover - depends on environment
        raise ConfigurationError(
            'The MCP server needs the "mcp" package: pip install "mcpyse[mcp]"'
        ) from exc
    return types, Server


def _instructions(toolkit: Toolkit) -> str:
    text = (
        f"Tools from {toolkit.name}. Access tier: up to {toolkit.max_tier.label}. "
        "Sensitive fields are redacted. Tools marked PREPARE-ONLY never execute: they return "
        "a proposed action for a human to approve. Every call is audited."
    )
    return text


def build_server(toolkit: Toolkit, *, caller: Optional[str] = "mcp") -> Any:
    """Build an ``mcp`` low-level ``Server`` exposing the toolkit's tools.

    The toolkit's :meth:`~mcpyse.toolkit.Toolkit.describe` output is published as the
    resource ``mcpyse://server/metadata``.

    Args:
        toolkit: The governed toolkit.
        caller: Caller id written to audit records for calls arriving over MCP.
    """
    import anyio

    types, Server = _require_mcp()  # noqa: N806

    def tool_defs() -> list:
        return [
            types.Tool.model_validate(
                {
                    "name": t.name,
                    "description": t.public_description(),
                    "inputSchema": t.public_schema(),
                    "annotations": {
                        "readOnlyHint": t.tier.label == "read",
                        "destructiveHint": t.prepare_only,
                    },
                }
            )
            for t in toolkit.tools()
        ]

    async def run_call(name: str, arguments: Optional[dict]) -> Any:
        result = await anyio.to_thread.run_sync(
            lambda: toolkit.call(name, arguments or {}, caller=caller)
        )
        payload = result.to_dict()
        return types.CallToolResult.model_validate(
            {
                "content": [{"type": "text", "text": json.dumps(payload, default=str)}],
                "structuredContent": payload,
                "isError": not result.ok,
            }
        )

    def metadata_text() -> str:
        return json.dumps(toolkit.describe(), default=str, indent=2)

    params = inspect.signature(Server.__init__).parameters
    if "on_list_tools" in params:  # mcp >= 2: handlers are constructor arguments

        async def on_list_tools(ctx: Any, params: Any) -> Any:
            return types.ListToolsResult(tools=tool_defs())

        async def on_call_tool(ctx: Any, params: Any) -> Any:
            return await run_call(params.name, params.arguments)

        async def on_list_resources(ctx: Any, params: Any) -> Any:
            return types.ListResourcesResult.model_validate({"resources": [_resource_dict()]})

        async def on_read_resource(ctx: Any, params: Any) -> Any:
            return types.ReadResourceResult.model_validate(
                {
                    "contents": [
                        {
                            "uri": METADATA_URI,
                            "mimeType": "application/json",
                            "text": metadata_text(),
                        }
                    ]
                }
            )

        return Server(
            toolkit.name,
            version=__version__,
            instructions=_instructions(toolkit),
            on_list_tools=on_list_tools,
            on_call_tool=on_call_tool,
            on_list_resources=on_list_resources,
            on_read_resource=on_read_resource,
        )

    # mcp 1.x: decorator registration
    server = Server(toolkit.name, version=__version__, instructions=_instructions(toolkit))

    @server.list_tools()  # type: ignore[misc]
    async def _list_tools() -> list:
        return tool_defs()

    @server.call_tool(validate_input=False)  # type: ignore[misc]
    async def _call_tool(name: str, arguments: dict) -> Any:
        return await run_call(name, arguments)

    @server.list_resources()  # type: ignore[misc]
    async def _list_resources() -> list:
        return [types.Resource.model_validate(_resource_dict())]

    @server.read_resource()  # type: ignore[misc]
    async def _read_resource(uri: Any) -> str:
        return metadata_text()

    return server


def _resource_dict() -> dict:
    return {
        "uri": METADATA_URI,
        "name": "server-metadata",
        "description": "Access tier, owner, data location and tool inventory for this server",
        "mimeType": "application/json",
    }


async def serve_stdio_async(toolkit: Toolkit, *, caller: Optional[str] = "mcp") -> None:
    """Serve over stdio until the client disconnects."""
    from mcp.server.stdio import stdio_server

    server = build_server(toolkit, caller=caller)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


def serve_stdio(toolkit: Toolkit, *, caller: Optional[str] = "mcp") -> None:
    """Blocking stdio server, the usual way to plug into a desktop MCP host."""
    import anyio

    anyio.run(lambda: serve_stdio_async(toolkit, caller=caller))


def http_app(toolkit: Toolkit, *, path: str = "/mcp", caller: Optional[str] = "mcp-http") -> Any:
    """Return a Starlette ASGI app serving streamable HTTP at ``path``.

    There is no multi-user auth here: run it behind the host's own auth / network controls.
    """
    server = build_server(toolkit, caller=caller)
    if not hasattr(server, "streamable_http_app"):  # pragma: no cover - mcp 1.x lowlevel
        raise ConfigurationError("HTTP transport needs mcp>=2 (or use stdio)")
    return server.streamable_http_app(streamable_http_path=path, stateless_http=True)


def serve_http(
    toolkit: Toolkit, *, host: str = "127.0.0.1", port: int = 8000, path: str = "/mcp"
) -> None:  # pragma: no cover - network
    """Run the streamable HTTP transport with uvicorn."""
    import uvicorn

    uvicorn.run(http_app(toolkit, path=path), host=host, port=port)
