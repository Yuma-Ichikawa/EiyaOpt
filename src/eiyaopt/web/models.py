"""Routes that read, solve and explain models."""

from __future__ import annotations

import contextlib
import json
import secrets
from typing import Any

from fastapi import Body, Depends, FastAPI, HTTPException
from fastapi.responses import StreamingResponse

from ..schema import Request as Job
from ..schema import Result
from ..workers import Busy, WorkerFailed, Workers
from .gate import Gate, documented, failures
from .requests import (
    AlternativesRequest,
    CheckRequest,
    ConvertRequest,
    DocumentRequest,
    ExportRequest,
    LandscapeRequest,
    ModelRequest,
    ReplanRequest,
    SafetyRequest,
    SolveRequest,
    SweepRequest,
    TradeoffRequest,
    WhyRequest,
)


def mount(app: FastAPI, gate: Gate, workers: Workers):
    _solving(app, gate, workers)
    _helping(app, gate, workers)
    _asking(app, gate, workers)


def _solving(app: FastAPI, gate: Gate, workers: Workers):
    @app.post("/api/solve", response_model=Result, openapi_extra=documented(Job))
    async def execute(job=Depends(gate.accept(Job))):
        request = {"op": "solve", "job": job.model_dump()}
        with failures():
            out = await workers.call(request, timeout=job.time_limit + 30)
        return {k: out[k] for k in Result.model_fields}

    @app.post("/api/solve/stream", openapi_extra=documented(SolveRequest))
    async def stream(job=Depends(gate.accept(SolveRequest))):
        """Server-sent events: job, progress and view (repeated), then result or error."""
        ident = secrets.token_hex(8)
        request = {"op": "solve", "job": job.model_dump(exclude={"lang", "watch"})}
        request |= {"lang": job.lang, "watch": job.watch}
        if gate.limits.shared and workers.busy >= workers.limit:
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

    @app.post("/api/stop/{ident}", dependencies=[Depends(gate.guard)])
    async def stop(ident: str, _: Any = Body(default=None)):
        """End a running solve early and keep its best solution."""
        return {"stopped": await workers.stop(ident)}


def _helping(app: FastAPI, gate: Gate, workers: Workers):
    @app.post("/api/convert", openapi_extra=documented(ConvertRequest))
    async def convert(job=Depends(gate.accept(ConvertRequest))):
        request = {"op": "convert", "content": job.content, "from": job.source}
        request |= {"to": job.target, "name": job.name}
        with failures():
            return await workers.call(request, timeout=60)

    @app.post("/api/export", openapi_extra=documented(ExportRequest))
    async def write(job=Depends(gate.accept(ExportRequest))):
        request = {"op": "export", "model": job.model.model_dump(), "to": job.target}
        with failures():
            return await workers.call(request, timeout=60)

    @app.post("/api/analyze", openapi_extra=documented(ModelRequest))
    async def analyze(job=Depends(gate.accept(ModelRequest))):
        with failures():
            request = {"op": "analyze", "model": job.model.model_dump(), "lang": job.lang}
            return await workers.call(request, timeout=30)

    @app.post("/api/relax", openapi_extra=documented(ModelRequest))
    async def relax(job=Depends(gate.accept(ModelRequest))):
        """Smallest change of the limits that makes an infeasible model solvable."""
        with failures():
            request = {"op": "relax", "model": job.model.model_dump()}
            return await workers.call(request, timeout=40)

    @app.post("/api/document", openapi_extra=documented(DocumentRequest))
    async def document(job=Depends(gate.accept(DocumentRequest))):
        """An Excel workbook (base64), a self-contained HTML report or an iCalendar file."""
        request = {"op": "document", "to": job.target, "lang": job.lang}
        request |= {"model": job.model.model_dump(), "result": None}
        if job.result:
            request["result"] = job.result.model_dump()
        with failures():
            return await workers.call(request, timeout=60)

    @app.post("/api/alternatives", openapi_extra=documented(AlternativesRequest))
    async def alternatives(job=Depends(gate.accept(AlternativesRequest))):
        """Different plans whose value is close to the best one."""
        with failures():
            request = {"op": "alternatives", **job.model_dump()}
            return await workers.call(request, timeout=job.count * job.time_limit + 30)

    @app.post("/api/landscape", openapi_extra=documented(LandscapeRequest))
    async def landscape(job=Depends(gate.accept(LandscapeRequest))):
        """The objective over two decisions, on a grid."""
        with failures():
            return await workers.call({"op": "landscape", **job.model_dump()}, timeout=20)

    @app.post("/api/sweep", openapi_extra=documented(SweepRequest))
    async def sweep(job=Depends(gate.accept(SweepRequest))):
        """Solve repeatedly while one number moves through a range."""
        with failures():
            return await workers.call(
                {"op": "sweep", **job.model_dump()}, timeout=job.steps * job.time_limit + 30
            )


def _asking(app: FastAPI, gate: Gate, workers: Workers):
    """Questions that come up once there is a plan."""

    async def ask(op: str, job, seconds: float):
        with failures():
            return await workers.call({"op": op, **job.model_dump()}, timeout=seconds + 30)

    @app.post("/api/check", openapi_extra=documented(CheckRequest))
    async def check(job=Depends(gate.accept(CheckRequest))):
        """Check and explain a plan that was made elsewhere."""
        return await ask("check", job, 0)

    @app.post("/api/tradeoff", openapi_extra=documented(TradeoffRequest))
    async def tradeoff(job=Depends(gate.accept(TradeoffRequest))):
        """Plans between the best first goal and the best second goal."""
        return await ask("tradeoff", job, job.time_limit)

    @app.post("/api/replan", openapi_extra=documented(ReplanRequest))
    async def replan(job=Depends(gate.accept(ReplanRequest))):
        """A plan for changed numbers that stays close to the old one."""
        return await ask("replan", job, job.time_limit)

    @app.post("/api/safety", openapi_extra=documented(SafetyRequest))
    async def safety(job=Depends(gate.accept(SafetyRequest))):
        """How often a plan survives wrong numbers, and what more certainty costs."""
        return await ask("safety", job, job.time_limit)

    @app.post("/api/why", openapi_extra=documented(WhyRequest))
    async def why(job=Depends(gate.accept(WhyRequest))):
        """What it costs, or what it breaks, if one decision takes another value."""
        return await ask("why", job, job.time_limit)
