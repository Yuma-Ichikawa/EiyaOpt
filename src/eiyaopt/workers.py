"""Asynchronous pool of solver processes, shared by the Studio and the MCP server."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Busy(RuntimeError):
    pass


class WorkerFailed(RuntimeError):
    pass


def command(*arguments: str) -> list[str]:
    """How to start this program again, also from inside a packaged application."""
    if getattr(sys, "frozen", False):
        suffix = ".exe" if os.name == "nt" else ""
        return [str(Path(sys.executable).with_name("eiyaopt-cli" + suffix)), *arguments]
    return [sys.executable, "-P", "-m", "eiyaopt", *arguments]


def environment() -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "EIYAOPT_TOKEN"}
    # Only the solvers may use several threads. Nested BLAS pools slow them down.
    env.update(OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1")
    env["PYTHONIOENCODING"] = "utf-8"
    return env


class Worker:
    def __init__(self, process):
        self.process = process
        self.served = 0

    @classmethod
    async def start(cls) -> Worker:
        process = await asyncio.create_subprocess_exec(
            *command("_worker"),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=environment(),
            limit=2**28,
            creationflags=_FLAGS,
        )
        worker = cls(process)
        try:
            if (await asyncio.wait_for(worker.receive(), 90))["type"] != "ready":
                raise WorkerFailed("The solver process did not start")
        except BaseException:
            await worker.kill()
            raise
        return worker

    async def send(self, message: dict):
        self.process.stdin.write(json.dumps(message, ensure_ascii=False).encode() + b"\n")
        await self.process.stdin.drain()

    async def receive(self) -> dict:
        line = await self.process.stdout.readline()
        if not line:
            raise WorkerFailed("The solver process ended unexpectedly")
        return json.loads(line)

    async def kill(self):
        if self.process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                self.process.kill()
            await self.process.wait()


class Workers:
    """With wait, extra requests queue up. Without it they fail at once with Busy."""

    def __init__(self, limit: int = 2, *, wait: bool = True):
        self.limit, self.wait = limit, wait
        self.busy = 0
        self.turn = asyncio.Condition()
        self.idle: list[Worker] = []
        self.active: dict[str, Worker] = {}
        self.chores: set[asyncio.Future] = set()

    async def stream(self, request: dict, *, timeout: float, ident: str = "") -> AsyncIterator:
        """Yield progress and view events, then exactly one result or error event."""
        if self.busy >= self.limit and not self.wait:
            raise Busy("Another calculation is running. Try again when it has finished")
        async with self.turn:
            await self.turn.wait_for(lambda: self.busy < self.limit)
            self.busy += 1
        worker, healthy = None, False
        try:
            async with asyncio.timeout(timeout):
                while self.idle and worker is None:
                    candidate = self.idle.pop()
                    if candidate.process.returncode is None:
                        worker = candidate
                worker = worker or await Worker.start()
                if ident:
                    self.active[ident] = worker
                await worker.send(request)
                while True:
                    event = await worker.receive()
                    if event["type"] not in ("progress", "view"):
                        worker.served += 1
                        healthy = worker.served < 200 and event["type"] != "failure"
                        break
                    yield event
            yield event
        finally:
            # A client that goes away cancels every await in here. The bookkeeping therefore
            # comes first and without waiting, and the rest runs in a task of its own.
            self.active.pop(ident, None)
            self.busy -= 1
            unwanted = worker
            if worker is not None and healthy and len(self.idle) < self.limit:
                self.idle.append(worker)
                unwanted = None
            task = asyncio.ensure_future(self._release(unwanted))
            self.chores.add(task)
            task.add_done_callback(self.chores.discard)

    async def _release(self, worker: Worker | None):
        async with self.turn:
            self.turn.notify_all()  # one of those who wait may have left in this moment
        if worker is not None:
            await worker.kill()

    async def call(self, request: dict, *, timeout: float, on_progress=None):
        """Run one request and return its data. ValueError means the input was wrong."""
        # Close the stream here, so that the process is free again before the caller goes on.
        async with contextlib.aclosing(self.stream(request, timeout=timeout)) as events:
            async for event in events:
                if event["type"] == "progress":
                    if on_progress:
                        await on_progress(event["data"])
                elif event["type"] == "view":
                    continue
                elif event["type"] == "result":
                    return event["data"]
                elif event["type"] == "error":
                    raise ValueError(event["data"])
                else:
                    raise WorkerFailed(event["data"])
        raise WorkerFailed("The solver process does not respond")

    async def stop(self, ident: str) -> bool:
        """Ask a running solve to return its best solution now."""
        worker = self.active.get(ident)
        if worker is None:
            return False
        await worker.send({"op": "stop"})
        return True

    async def close(self):
        for worker in [*self.idle, *self.active.values()]:
            await worker.kill()
        self.idle.clear()
        await asyncio.gather(*self.chores, return_exceptions=True)
