"""The Studio itself, and what it needs to know about this computer."""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__, gpu, updates
from ..engines.solvers.cpsat import HAS_CPSAT
from ..schema import Request as Job
from ..templates import catalog
from ..workers import command
from .gate import Gate

STUDIO = Path(__file__).parents[1] / "studio"


def mount(app: FastAPI, gate: Gate, *, in_window: bool, has_mcp: bool):
    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(STUDIO / "index.html")

    app.mount("/assets", StaticFiles(directory=STUDIO / "assets"), name="assets")

    @app.get("/healthz")
    async def health():
        return {"status": "ok", "version": __version__, "auth_required": bool(gate.token)}

    @app.get("/llms.txt", include_in_schema=False)
    async def llms():
        path = STUDIO.parent / "assistant.md"
        return PlainTextResponse(path.read_text(encoding="utf8"), media_type="text/markdown")

    @app.get("/api/schema")
    async def schema():
        return JSONResponse(Job.model_json_schema())

    @app.get("/api/templates")
    async def templates(lang: Literal["ja", "en"] = "en"):
        return catalog(lang, large=True)

    @app.get("/api/update", dependencies=[Depends(gate.guard)])
    def update():
        """Whether there is a newer version. Runs only when a person asks for it."""
        if gate.limits.shared:
            raise HTTPException(403, "The operator of this server takes care of updates")
        try:
            return updates.look()
        except OSError as exc:
            raise HTTPException(502, "GitHub could not be reached") from exc

    @app.get("/api/info", dependencies=[Depends(gate.guard)])
    async def info(request: Request):
        """What the Studio needs to show connection instructions for AI clients."""
        launcher = command("mcp")
        suffix = ".exe" if os.name == "nt" else ""
        installed = Path(sys.executable).with_name("eiyaopt" + suffix)
        if not getattr(sys, "frozen", False) and installed.exists():
            launcher = [str(installed), "mcp"]
        return {
            "version": __version__,
            "cores": os.cpu_count() or 1,
            "engines": ["highs", *(["cpsat"] if HAS_CPSAT else [])],
            "gpu": await asyncio.to_thread(gpu.describe),
            "max_seconds": gate.limits.seconds,
            "desktop": in_window,
            "updates": not gate.limits.shared,
            "mcp": has_mcp,
            "mcp_command": None if gate.limits.shared else launcher,
            "mcp_url": f"{str(request.base_url).rstrip('/')}/mcp",
        }
