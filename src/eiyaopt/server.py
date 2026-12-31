"""Studio service: static files, a JSON API and the MCP endpoint.

Without a token the service answers only this computer. With EIYAOPT_TOKEN it can listen
elsewhere, and every API and MCP request must carry the token.
"""

from __future__ import annotations

import contextlib

from fastapi import FastAPI, Request

from . import __version__
from .autopilot import local
from .autopilot.service import mount as mount_autopilot
from .web import models, pages, tools, window
from .web.gate import CSP, LOCAL, Gate, Limits, token_from_env
from .workers import Workers

__all__ = ["LOCAL", "create_app", "token_from_env"]

_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


def create_app(
    token: str | None = None, *, shared: bool | None = None, mcp: bool = True, desktop=None
):
    token = token_from_env() if token is None else token
    limits = Limits(bool(token) if shared is None else shared)
    gate = Gate(token, limits)
    # A person's own windows take turns. A shared server refuses instead of piling up work.
    workers = Workers(limit=2, wait=not limits.shared)
    assistant_tools = tools.create(workers, limits.seconds) if mcp else None

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with contextlib.AsyncExitStack() as stack:
            if assistant_tools is not None:
                await stack.enter_async_context(
                    assistant_tools.router.lifespan_context(assistant_tools)
                )
            try:
                yield
            finally:
                await workers.close()
                local.release()  # at the very end there are no threads to hand this to

    app = FastAPI(
        title="EiyaOpt",
        version=__version__,
        description="Linear, mixed-integer and nonlinear optimization with verified results. "
        "Send a model as JSON, or convert plain-text algebra with /api/convert.",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def protect(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(_HEADERS)
        return response

    pages.mount(app, gate, in_window=desktop is not None, has_mcp=assistant_tools is not None)
    models.mount(app, gate, workers)
    mount_autopilot(app, gate, workers)
    if desktop is not None:
        window.mount(app, gate, desktop)
    if assistant_tools is not None:
        tools.mount(app, gate, assistant_tools)
    return app
