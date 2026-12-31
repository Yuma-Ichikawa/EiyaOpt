"""HTTP routes of the autopilot. Long steps are streamed as server-sent events."""

from __future__ import annotations

import asyncio
import base64
import binascii
import contextlib
import json
import os
import threading
from typing import Literal

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import Field

from ..schema import Strict
from ..web.gate import Gate, documented
from ..workers import Busy, WorkerFailed, Workers
from . import brains, documents, local, material
from .agent import GUIDE, Autopilot, Stopped, Task

_END = object()


class FileIn(Strict):
    name: str = Field(min_length=1, max_length=300)
    content: str  # base64


class Answer(Strict):
    question: str = Field(max_length=2000)
    answer: str = Field(max_length=5000)


class PlanRequest(Strict):
    goal: str = Field(default="", max_length=50_000)
    files: list[FileIn] = Field(default=[], max_length=20)
    answers: list[Answer] = Field(default=[], max_length=20)
    assume: bool = False
    previous: str = Field(default="", max_length=50_000)
    recipe: str = Field(default="", max_length=50_000)
    title: str = Field(default="", max_length=200)
    unit: str = Field(default="", max_length=50)
    time_limit: float = Field(default=30, gt=0, le=86400)
    threads: int = Field(default=0, ge=0, le=256)
    lang: Literal["ja", "en"] = "en"


class ChoiceRequest(Strict):
    kind: Literal["none", "claude", "server", "local"]
    model: str = Field(default="", max_length=1000)
    url: str = Field(default="", max_length=500, pattern=r"^(https?://[^\s]+)?$")
    key: str | None = Field(default=None, max_length=500)


class DownloadRequest(Strict):
    id: str = Field(max_length=200)


def configured() -> brains.Choice:
    """EIYAOPT_AI, such as claude:claude-opus-5-6, wins over the saved choice."""
    if given := os.getenv("EIYAOPT_AI"):
        kind, _, model = given.partition(":")
        if kind in ("claude", "local"):
            return brains.Choice(kind, model)
        url, _, model = given.partition("#")
        return brains.Choice("server", model, url)
    return brains.load_choice()


def ready(choice: brains.Choice) -> bool:
    if choice.kind == "claude":
        return brains.claude_ready()
    if choice.kind == "local":
        return local.runtime() is not None and os.path.exists(choice.model)
    return choice.kind == "server" and bool(choice.url and choice.model)


def status() -> dict:
    choice = configured()
    known = local.CATALOG.get(os.path.basename(choice.model), {}).get("title")
    return {
        "choice": {
            "kind": choice.kind, "model": choice.model, "url": choice.url,
            "label": known or choice.label, "private": choice.private,
        },
        "ready": ready(choice),
        "claude": {"ready": brains.claude_ready(), "models": brains.CLAUDE_MODELS},
        "servers": brains.servers(),
        "local": {
            "supported": local.supported(), "memory": round(local.memory()),
            "catalog": local.catalog(), "models": local.models(),
        },
    }  # fmt: skip


def received(job: PlanRequest) -> tuple[str, material.Dossier]:
    files = []
    for f in job.files:
        try:
            files.append((f.name, base64.b64decode(f.content, validate=True)))
        except (binascii.Error, ValueError) as exc:
            raise ValueError(f"{f.name} arrived damaged") from exc
    goal, tables = material.pasted(job.goal)
    dossier = documents.read(files)
    dossier.tables += tables
    if not goal and not dossier.tables and not dossier.texts and not dossier.images:
        raise ValueError("Describe the decision or add a file")
    return goal, dossier


def _events(work, on_leave=lambda: None):
    """Run `work(emit)` in a thread and stream what it emits. Leaving the page stops it."""
    loop, queue = asyncio.get_running_loop(), asyncio.Queue()
    gone = threading.Event()

    def emit(kind, data):
        if gone.is_set():
            raise Stopped
        loop.call_soon_threadsafe(queue.put_nowait, (kind, data))

    def body():
        try:
            emit("result", work(emit))
        except Stopped:
            pass
        except (ValueError, brains.BrainError, Busy, WorkerFailed) as exc:
            with contextlib.suppress(Stopped):
                emit("error", str(exc))
        except TimeoutError:
            with contextlib.suppress(Stopped):
                emit("error", "The calculation exceeded its time limit")
        except Exception as exc:  # noqa: BLE001 - tell the person instead of hanging
            with contextlib.suppress(Stopped):
                emit("error", f"{type(exc).__name__}: {exc}"[:300])
        finally:
            with contextlib.suppress(RuntimeError):  # the loop may be closed by now
                loop.call_soon_threadsafe(queue.put_nowait, _END)

    async def stream():
        threading.Thread(target=body, daemon=True).start()
        try:
            while (item := await queue.get()) is not _END:
                kind, data = item
                yield f"data: {json.dumps({'type': kind, 'data': data}, ensure_ascii=False)}\n\n"
        finally:
            gone.set()
            on_leave()

    return StreamingResponse(stream(), media_type="text/event-stream")


def mount(app: FastAPI, gate: Gate, workers: Workers):
    def private():
        """On a shared server the operator chooses the AI, not the visitors."""
        if gate.limits.shared:
            raise HTTPException(403, "The operator of this server chooses the AI")

    @app.get("/api/ai", dependencies=[Depends(gate.guard)])
    async def ai():
        if gate.limits.shared:
            choice = configured()
            chosen = {"kind": choice.kind, "label": choice.label, "private": False}
            return {"choice": chosen, "ready": ready(choice), "managed": True}
        return await asyncio.to_thread(status)

    @app.post("/api/ai", dependencies=[Depends(gate.guard), Depends(private)])
    async def choose(job=Depends(gate.accept(ChoiceRequest))):
        choice = brains.Choice(job.kind, job.model, job.url)
        if job.kind == "local":
            choice.model = next(
                (
                    m["path"]
                    for m in local.models()
                    if job.model in (m["path"], os.path.basename(m["path"]))
                ),
                job.model,
            )
            if not (choice.model.endswith(".gguf") and os.path.isfile(choice.model)):
                raise HTTPException(422, "Choose a GGUF file")
            await asyncio.to_thread(local.install_runtime)
        else:
            await asyncio.to_thread(local.release)
        kept = True
        if job.key is not None:
            kept = await asyncio.to_thread(brains.save_key, choice, job.key.strip())
        brains.save_choice(choice)
        return {**await asyncio.to_thread(status), "key_kept": kept}

    @app.post("/api/ai/warm", dependencies=[Depends(gate.guard), Depends(private)])
    async def warm():
        choice = configured()
        if choice.kind == "local" and ready(choice):

            def work():
                with contextlib.suppress(Exception):  # the real request will tell
                    local.warm(choice.model, GUIDE.read_text(encoding="utf8"))

            threading.Thread(target=work, daemon=True).start()
        return {}

    @app.post("/api/ai/download", dependencies=[Depends(gate.guard), Depends(private)])
    async def download(job=Depends(gate.accept(DownloadRequest))):
        stop = threading.Event()

        def work(emit):
            last = 0.0

            def report(done, size):
                nonlocal last
                if done / size - last >= 0.002 or done >= size:
                    last = done / size
                    emit("progress", {"done": done, "size": size})

            path = local.download(job.id, report, stop)
            brains.save_choice(brains.Choice("local", str(path)))
            return status()

        return _events(work, stop.set)

    @app.post("/api/plan", openapi_extra=documented(PlanRequest))
    async def plan(job=Depends(gate.accept(PlanRequest))):
        """Documents and a goal in, a proven plan with its effect out."""
        if job.time_limit > gate.limits.seconds:
            raise HTTPException(
                422, f"The time limit must not exceed {gate.limits.seconds} seconds"
            )
        try:
            goal, dossier = await asyncio.to_thread(received, job)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        loop = asyncio.get_running_loop()
        pending: set = set()

        def run(request, on_progress=None):
            async def tell(x):
                if on_progress:
                    await asyncio.to_thread(on_progress, x)

            limit = request.get("job", {}).get("time_limit", 30) + 60
            future = asyncio.run_coroutine_threadsafe(
                workers.call(request, timeout=limit, on_progress=tell), loop
            )
            pending.add(future)
            try:
                return future.result()
            except asyncio.CancelledError:
                raise Stopped from None
            finally:
                pending.discard(future)

        def work(emit):
            brain = None
            if not job.recipe:
                emit("connecting", {"label": configured().label})
                brain = brains.connect(configured())
            fields = job.model_dump(include={
                "answers", "assume", "previous", "recipe", "title", "unit", "time_limit", "threads", "lang",
            })  # fmt: skip
            return Autopilot(brain, run, emit).solve(Task(goal, dossier, **fields))

        return _events(work, lambda: [f.cancel() for f in list(pending)])
