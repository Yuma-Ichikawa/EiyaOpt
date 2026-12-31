"""One model in memory, started on demand and gone when nobody uses it."""

from __future__ import annotations

import os
import secrets
import socket
import subprocess
import sys
import threading
from pathlib import Path
from time import monotonic, sleep

from ...workers import command
from ..brains import BrainError
from .install import runtime

CONTEXT = 32768


THOUGHTS = 2500  # tokens a model may think before it answers


IDLE = 900  # seconds until an unused model leaves the memory


def keep(arguments: list[str]) -> int:
    """Run a program for as long as the parent holds our input open. If the parent dies, however
    suddenly, the pipe closes and the model leaves the memory with it."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    process = subprocess.Popen(arguments, stdin=subprocess.DEVNULL, creationflags=flags)

    def listen():
        while sys.stdin.buffer.read(1):
            pass
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()

    threading.Thread(target=listen, daemon=True).start()
    return process.wait()


class _Service:
    """One model in memory, started on demand and released when nobody uses it."""

    def __init__(self):
        self.lock = threading.Lock()
        self.process: subprocess.Popen | None = None
        self.path, self.url, self.key, self.used = "", "", "", 0.0

    def alive(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self, path: str) -> tuple[str, str]:
        with self.lock:
            self.used = monotonic()
            if self.alive() and self.path == path:
                return self.url, self.key
            self._end()
            program = runtime()
            if program is None:
                raise BrainError("The local AI is not installed yet. Set it up in Settings")
            if not Path(path).is_file():
                raise BrainError("The model file is gone. Choose another one in Settings")
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                port = s.getsockname()[1]
            self.key = secrets.token_hex(24)
            # Only this process may use it: a random key, no page of other origins, no network.
            self.process = subprocess.Popen(
                [
                    *command("_keep"),
                    *(str(program), "--model", path, "--host", "127.0.0.1", "--port", str(port)),
                    *("--ctx-size", str(CONTEXT), "--parallel", "1", "--no-ui", "--offline"),
                    # Names of columns come up again and again. Guess them from the text so far.
                    *("--spec-type", "ngram-simple", "--spec-ngram-simple-size-n", "4"),
                    *("--spec-ngram-simple-size-m", "16"),
                    *("--reasoning-budget", str(THOUGHTS)),
                    *("--cors-origins", "localhost", "--log-disable"),
                ],
                env={**os.environ, "LLAMA_API_KEY": self.key},
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )  # fmt: skip
            self.path, self.url = path, f"http://127.0.0.1:{port}/v1"
            self._wait(port)
            threading.Thread(target=self._watch, args=(self.process,), daemon=True).start()
            return self.url, self.key

    def _wait(self, port):
        import httpx2 as http

        end = monotonic() + 180
        while monotonic() < end:
            if not self.alive():
                raise BrainError(
                    "The model could not be loaded. It may be too large for this computer"
                )
            try:
                if http.get(f"http://127.0.0.1:{port}/health", timeout=2).status_code == 200:
                    return
            except http.HTTPError:
                pass
            sleep(0.2)
        self._end()
        raise BrainError("Loading the model took too long")

    def _watch(self, process):
        while process.poll() is None:
            sleep(20)
            with self.lock:
                if self.process is process and monotonic() - self.used > IDLE:
                    self._end()

    def _end(self):
        if self.alive():
            self.process.stdin.close()
            try:
                self.process.wait(12)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None

    def end(self):
        with self.lock:
            self._end()


def warm(path: str, system: str):
    """Load a model and let it read its instructions, while the person is still typing."""
    import httpx2 as http

    url, key = serve(path)
    body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": ""}],
            "max_tokens": 1}  # fmt: skip
    http.post(
        f"{url}/chat/completions",
        json=body,
        headers={"Authorization": f"Bearer {key}"},
        timeout=120,
    )


_service = _Service()


serve, release = _service.start, _service.end


def touch():
    """The model is in use. Without this it leaves the memory after a while."""
    _service.used = monotonic()
