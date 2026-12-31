"""The MCP endpoint: the same tools for assistants, behind the same gate."""

from __future__ import annotations

import contextlib

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ..workers import Workers
from .gate import LOCAL, Gate, refusal


class Direct:
    """Serve /mcp itself instead of redirecting to /mcp/. Not every client repeats a POST."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] == "/mcp":
            scope = scope | {"path": "/mcp/", "raw_path": b"/mcp/"}
        await self.app(scope, receive, send)


def create(workers: Workers, seconds: float):
    """The application of the MCP server, or None if MCP is not installed."""
    server = None
    with contextlib.suppress(ImportError):
        from ..mcp_server import create_server

        server = create_server(workers=workers, max_seconds=seconds)
    if server is None:
        return None
    from mcp.server.transport_security import TransportSecuritySettings

    # Authentication and the host check run in front of this mounted application.
    return server.streamable_http_app(
        streamable_http_path="/",
        stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )


def _foreign(request: Request, gate: Gate) -> tuple[int, str] | None:
    client = request.client.host if request.client else None
    refused = refusal(request.headers, client, request.url.hostname, gate.token)
    origin = request.headers.get("origin")
    if refused is None and not gate.token and origin and "://" in origin:
        host = origin.split("://", 1)[1].rsplit(":", 1)[0].strip("[]")
        if host not in LOCAL:
            return 403, "This web page is not allowed to connect"
    return refused


def mount(app: FastAPI, gate: Gate, tools):
    async def guarded(scope, receive, send):
        if scope["type"] == "http" and (refused := _foreign(Request(scope), gate)):
            return await JSONResponse({"detail": refused[1]}, refused[0])(scope, receive, send)
        return await tools(scope, receive, send)

    app.mount("/mcp", guarded)
    app.add_middleware(Direct)
