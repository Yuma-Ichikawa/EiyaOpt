"""Studio service: static files, a JSON API and the MCP endpoint.

Without a token the service answers only this computer. With EIYAOPT_TOKEN it can listen
elsewhere, and every API and MCP request must carry the token.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import secrets
import sys
from pathlib import Path
from typing import Any, Literal

from fastapi import Body, Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, ValidationError

from . import __version__, gpu
from .autopilot import local as local_ai
from .autopilot.service import mount as mount_autopilot
from .engines.solvers.cpsat import HAS_CPSAT
from .schema import Problem, Result, Strict, loads
from .schema import Request as Job
from .templates import catalog
from .workers import Busy, WorkerFailed, Workers, command

STUDIO = Path(__file__).parent / "studio"
LOCAL = {"127.0.0.1", "::1", "localhost"}
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
    "connect-src 'self'; font-src 'self'; manifest-src 'self'; frame-ancestors 'none'; "
    "base-uri 'none'; form-action 'none'"
)


class Limits:
    """A shared deployment gets tighter limits than a person's own computer."""

    def __init__(self, shared: bool):
        self.shared = shared
        self.bytes = 2**20 if shared else 2**26
        self.seconds = 60 if shared else 86400
        self.variables = 5000 if shared else 1_000_000
        self.constraints = 5000 if shared else 1_000_000
        self.nonzeros = 50_000 if shared else 10_000_000


class SolveRequest(Job):
    lang: Literal["ja", "en"] = "en"
    watch: bool = False  # also send what a picture of the search needs


class ConvertRequest(Strict):
    content: str
    source: Literal["text", "json", "lp", "mps", "xlsx"] = "text"
    target: Literal["text", "json", "lp", "mps", "python"] | None = None
    name: str | None = None


class ExportRequest(Strict):
    model: Problem
    target: Literal["text", "json", "lp", "mps", "python"]


class ModelRequest(Strict):
    model: Problem


class DocumentRequest(Strict):
    model: Problem
    result: Result | None = None
    target: Literal["xlsx", "html"]
    lang: Literal["ja", "en"] = "en"


class AlternativesRequest(Strict):
    model: Problem
    result: Result
    count: int = Field(default=3, ge=1, le=10)
    within: float = Field(default=0.05, ge=0, le=1)
    time_limit: float = Field(default=5, gt=0, le=60)


class SweepRequest(Strict):
    model: Problem
    kind: Literal["rhs", "objective", "lb", "ub"]
    name: str
    start: float
    stop: float
    steps: int = Field(default=11, ge=2, le=51)
    time_limit: float = Field(default=5, gt=0, le=60)


class SaveRequest(Strict):
    name: str = Field(min_length=1, max_length=300)
    content: str
    base64: bool = False


class LinkRequest(Strict):
    url: str = Field(max_length=20_000)


class AnswerRequest(Strict):
    value: str | bool | float | None


def token_from_env() -> str:
    token = os.getenv("EIYAOPT_TOKEN", "")
    if token and (
        not token.isascii() or len(token) < 32 or not token.isprintable() or " " in token
    ):
        raise ValueError("EIYAOPT_TOKEN needs at least 32 ASCII characters without spaces")
    return token


def _allowed(headers, client, hostname, token) -> tuple[int, str] | None:
    if token:
        given = headers.get("authorization", "").encode()
        if not secrets.compare_digest(given, f"Bearer {token}".encode()):
            return 401, "An API token is required"
    elif client not in LOCAL or hostname not in LOCAL:
        # The host check also stops web pages that rebind their own domain to this machine.
        return 403, "Access from other computers needs EIYAOPT_TOKEN"
    return None


class _Direct:
    """Serve /mcp itself instead of redirecting to /mcp/. Not every client repeats a POST."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"] == "/mcp":
            scope = scope | {"path": "/mcp/", "raw_path": b"/mcp/"}
        await self.app(scope, receive, send)


def create_app(
    token: str | None = None,
    *,
    shared: bool | None = None,
    mcp: bool = True,
    desktop=None,
):
    token = token_from_env() if token is None else token
    limits = Limits(bool(token) if shared is None else shared)
    # A person's own windows take turns. A shared server refuses instead of piling up work.
    workers = Workers(limit=2, wait=not limits.shared)
    server = None
    if mcp:
        with contextlib.suppress(ImportError):
            from .mcp_server import create_server

            server = create_server(workers=workers, max_seconds=limits.seconds)
    tools = None
    if server is not None:
        from mcp.server.transport_security import TransportSecuritySettings

        # Authentication and the host check run in front of this mounted application.
        tools = server.streamable_http_app(
            streamable_http_path="/",
            stateless_http=True,
            transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        )

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with contextlib.AsyncExitStack() as stack:
            if tools is not None:
                await stack.enter_async_context(tools.router.lifespan_context(tools))
            try:
                yield
            finally:
                await workers.close()
                local_ai.release()  # at the very end there are no threads to hand this to

    app = FastAPI(
        title="EiyaOpt",
        version=__version__,
        description="Linear, mixed-integer and convex quadratic optimization with verified "
        "results. Send a model as JSON, or convert plain-text algebra with /api/convert.",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def protect(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(
            {
                "Content-Security-Policy": CSP,
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Cache-Control": "no-store",
            }
        )
        return response

    async def guard(request: Request):
        refusal = _allowed(
            request.headers,
            request.client.host if request.client else None,
            request.url.hostname,
            token,
        )
        if refusal:
            headers = {"WWW-Authenticate": "Bearer"} if refusal[0] == 401 else None
            raise HTTPException(*refusal, headers=headers)

    async def body(request: Request) -> Any:
        kind = request.headers.get("content-type", "").partition(";")[0].strip().lower()
        if kind != "application/json":
            raise HTTPException(415, "Send application/json")
        data = bytearray()
        try:
            async with asyncio.timeout(30):
                async for chunk in request.stream():
                    if len(data) + len(chunk) > limits.bytes:
                        size = limits.bytes // 2**20
                        raise HTTPException(413, f"The input must not exceed {size} MiB")
                    data.extend(chunk)
        except TimeoutError as exc:
            raise HTTPException(408, "Receiving the input timed out") from exc
        try:
            return loads(bytes(data))
        except (ValueError, RecursionError):
            raise HTTPException(
                422, "Invalid JSON. Check the syntax, the numbers and duplicate keys"
            ) from None

    def accept(schema):
        """Dependency that authenticates, bounds, parses and validates one request body."""

        async def dependency(request: Request, _: None = Depends(guard)):
            data = await body(request)
            try:
                value = schema.model_validate(data)
            except (ValidationError, RecursionError) as exc:
                if isinstance(exc, RecursionError):
                    raise HTTPException(422, "The JSON is nested too deeply") from None
                first = exc.errors(include_url=False, include_input=False)[0]
                where = ".".join(map(str, first["loc"]))
                message = f"{where} {first['msg']}"[:500].encode("utf8", "replace").decode()
                raise HTTPException(422, message) from None
            model = getattr(value, "model", None)
            if isinstance(model, Problem) and (
                len(model.variables) > limits.variables
                or len(model.constraints) > limits.constraints
                or sum(len(r.terms) for r in model.constraints) > limits.nonzeros
            ):
                raise HTTPException(
                    413, "The model is too large for this server. Use the command line"
                )
            if getattr(value, "time_limit", 0) > limits.seconds:
                raise HTTPException(
                    422, f"The time limit must not exceed {limits.seconds} seconds"
                )
            return value

        return dependency

    def documented(schema):
        return {
            "requestBody": {
                "required": True,
                "content": {"application/json": {"schema": schema.model_json_schema()}},
            }
        }

    @contextlib.contextmanager
    def failures():
        try:
            yield
        except Busy as exc:
            raise HTTPException(429, str(exc), headers={"Retry-After": "2"}) from exc
        except TimeoutError as exc:
            raise HTTPException(504, "The calculation exceeded its time limit") from exc
        except WorkerFailed as exc:
            raise HTTPException(500, str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/", include_in_schema=False)
    async def index():
        return FileResponse(STUDIO / "index.html")

    app.mount("/assets", StaticFiles(directory=STUDIO / "assets"), name="assets")

    @app.get("/healthz")
    async def health():
        return {"status": "ok", "version": __version__, "auth_required": bool(token)}

    @app.get("/llms.txt", include_in_schema=False)
    async def llms():
        path = Path(__file__).parent / "assistant.md"
        return PlainTextResponse(path.read_text(encoding="utf8"), media_type="text/markdown")

    @app.get("/api/schema")
    async def schema():
        return JSONResponse(Job.model_json_schema())

    @app.get("/api/templates")
    async def templates(lang: Literal["ja", "en"] = "en"):
        return catalog(lang)

    @app.get("/api/info", dependencies=[Depends(guard)])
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
            "max_seconds": limits.seconds,
            "desktop": desktop is not None,
            "mcp": server is not None,
            "mcp_command": None if limits.shared else launcher,
            "mcp_url": f"{str(request.base_url).rstrip('/')}/mcp",
        }

    @app.post("/api/solve", response_model=Result, openapi_extra=documented(Job))
    async def execute(job=Depends(accept(Job))):
        request = {"op": "solve", "job": job.model_dump()}
        with failures():
            out = await workers.call(request, timeout=job.time_limit + 30)
        return {k: out[k] for k in Result.model_fields}

    @app.post("/api/solve/stream", openapi_extra=documented(SolveRequest))
    async def stream(job=Depends(accept(SolveRequest))):
        """Server-sent events: job, progress and view (repeated), then result or error."""
        ident = secrets.token_hex(8)
        request = {"op": "solve", "job": job.model_dump(exclude={"lang", "watch"})}
        request |= {"lang": job.lang, "watch": job.watch}
        if limits.shared and workers.busy >= workers.limit:
            raise HTTPException(
                429, "Another calculation is running", headers={"Retry-After": "2"}
            )

        async def events():
            def pack(kind, data):
                return f"data: {json.dumps({'type': kind, 'data': data}, ensure_ascii=False)}\n\n"

            yield pack("job", {"id": ident})
            try:
                async with contextlib.aclosing(
                    workers.stream(request, timeout=job.time_limit + 30, ident=ident)
                ) as source:
                    async for event in source:
                        yield pack(event["type"], event["data"])
            except TimeoutError:
                yield pack("error", "The calculation exceeded its time limit")
            except (Busy, WorkerFailed) as exc:
                yield pack("error", str(exc))

        return StreamingResponse(events(), media_type="text/event-stream")

    @app.post("/api/stop/{ident}", dependencies=[Depends(guard)])
    async def stop(ident: str, _: Any = Body(default=None)):
        """End a running solve early and keep its best solution."""
        return {"stopped": await workers.stop(ident)}

    @app.post("/api/convert", openapi_extra=documented(ConvertRequest))
    async def convert(job=Depends(accept(ConvertRequest))):
        request = {"op": "convert", "content": job.content, "from": job.source}
        request |= {"to": job.target, "name": job.name}
        with failures():
            return await workers.call(request, timeout=60)

    @app.post("/api/export", openapi_extra=documented(ExportRequest))
    async def write(job=Depends(accept(ExportRequest))):
        request = {"op": "export", "model": job.model.model_dump(), "to": job.target}
        with failures():
            return await workers.call(request, timeout=60)

    @app.post("/api/analyze", openapi_extra=documented(ModelRequest))
    async def analyze(job=Depends(accept(ModelRequest))):
        with failures():
            request = {"op": "analyze", "model": job.model.model_dump()}
            return await workers.call(request, timeout=30)

    @app.post("/api/relax", openapi_extra=documented(ModelRequest))
    async def relax(job=Depends(accept(ModelRequest))):
        """Smallest change of the limits that makes an infeasible model solvable."""
        with failures():
            request = {"op": "relax", "model": job.model.model_dump()}
            return await workers.call(request, timeout=40)

    @app.post("/api/document", openapi_extra=documented(DocumentRequest))
    async def document(job=Depends(accept(DocumentRequest))):
        """An Excel workbook (base64) or a self-contained HTML report."""
        request = {"op": "document", "to": job.target, "lang": job.lang}
        request |= {"model": job.model.model_dump(), "result": None}
        if job.result:
            request["result"] = job.result.model_dump()
        with failures():
            return await workers.call(request, timeout=60)

    @app.post("/api/alternatives", openapi_extra=documented(AlternativesRequest))
    async def alternatives(job=Depends(accept(AlternativesRequest))):
        """Different plans whose value is close to the best one."""
        with failures():
            request = {"op": "alternatives", **job.model_dump()}
            return await workers.call(request, timeout=job.count * job.time_limit + 30)

    @app.post("/api/sweep", openapi_extra=documented(SweepRequest))
    async def sweep(job=Depends(accept(SweepRequest))):
        """Solve repeatedly while one number moves through a range."""
        with failures():
            return await workers.call(
                {"op": "sweep", **job.model_dump()}, timeout=job.steps * job.time_limit + 30
            )

    mount_autopilot(
        app, accept=accept, guard=guard, workers=workers, limits=limits, documented=documented
    )

    if desktop is not None:
        # Plain functions run in a thread, so an open file dialog does not block the server.
        @app.post("/api/desktop/save", include_in_schema=False)
        def save(job=Depends(accept(SaveRequest))):
            return {"saved": desktop.save(job.name, job.content, job.base64)}

        @app.post("/api/desktop/open", include_in_schema=False)
        def open_link(job=Depends(accept(LinkRequest))):
            return {"opened": bool(desktop.open_link(job.url))}

        @app.post("/api/desktop/answer", include_in_schema=False)
        def answer(job=Depends(accept(AnswerRequest))):
            desktop.answer(job.value)
            return {}

    if tools is not None:

        async def guarded(scope, receive, send):
            if scope["type"] == "http":
                request = Request(scope)
                client = request.client.host if request.client else None
                refusal = _allowed(request.headers, client, request.url.hostname, token)
                origin = request.headers.get("origin")
                if refusal is None and not token and origin and "://" in origin:
                    host = origin.split("://", 1)[1].rsplit(":", 1)[0].strip("[]")
                    if host not in LOCAL:
                        refusal = 403, "This web page is not allowed to connect"
                if refusal:
                    response = JSONResponse({"detail": refusal[1]}, refusal[0])
                    return await response(scope, receive, send)
            return await tools(scope, receive, send)

        app.mount("/mcp", guarded)
        app.add_middleware(_Direct)
    return app
