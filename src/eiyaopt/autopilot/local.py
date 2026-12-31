"""Run a language model on this computer with llama.cpp. Everything downloaded is pinned by hash."""

from __future__ import annotations

import atexit
import hashlib
import os
import platform
import secrets
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from time import monotonic, sleep

from ..jobs import home
from ..workers import command
from .brains import BrainError

CONTEXT = 32768
THOUGHTS = 2500  # tokens a model may think before it answers
IDLE = 900  # seconds until an unused model leaves the memory
_BUILD = "b13844"
_RELEASE = f"https://github.com/ggml-org/llama.cpp/releases/download/{_BUILD}/llama-{_BUILD}-bin-"
_RUNTIMES = {
    ("darwin", "arm64"): (
        "macos-arm64.tar.gz",
        "5e0b0e6a28b22e19a813bb3a9ecc808d02f932882c24909fb0f665f89da9f3af",
    ),
    ("linux", "x64"): (
        "ubuntu-x64.tar.gz",
        "156fcaa670d7232719d14be624fffa1e0d02423435722278b88413ae7e0d55b8",
    ),
    ("linux", "arm64"): (
        "ubuntu-arm64.tar.gz",
        "197ad38e9c4b98d6428dd0d495036636b6ab3aaf11b75f01d5e6aadd45392372",
    ),
    ("win32", "x64"): (
        "win-cpu-x64.zip",
        "afcdf0b07663df5b8486758143a9304939f077851f4de97d06a8588f3ea35742",
    ),
    ("win32", "arm64"): (
        "win-cpu-arm64.zip",
        "6f1ff29c235a548f9c164385812076d036594cf9fac14f222b3736690336b357",
    ),
}
# Apache 2.0 licensed. Memory is what the whole computer should have.
CATALOG = {
    "gpt-oss-20b-Q4_K_M.gguf": {
        "title": "gpt-oss 20B",
        "size": 11624759488,
        "memory": 24,
        "url": "https://huggingface.co/unsloth/gpt-oss-20b-GGUF/resolve/d449b42d93e1c2c7bda5312f5c25c8fb91dfa9b4/gpt-oss-20b-Q4_K_M.gguf",
        "sha256": "c27536640e410032865dc68781d80a08b98f8db5e93575919af8ccc0568aeb4f",
    },
    "Qwen3.5-9B-Q4_K_M.gguf": {
        "title": "Qwen3.5 9B",
        "size": 5680522464,
        "memory": 16,
        "url": "https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/resolve/3885219b6810b007914f3a7950a8d1b469d598a5/Qwen3.5-9B-Q4_K_M.gguf",
        "sha256": "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8",
    },
    "Qwen3.5-4B-Q4_K_M.gguf": {
        "title": "Qwen3.5 4B",
        "size": 2740937888,
        "memory": 8,
        "url": "https://huggingface.co/unsloth/Qwen3.5-4B-GGUF/resolve/e87f176479d0855a907a41277aca2f8ee7a09523/Qwen3.5-4B-Q4_K_M.gguf",
        "sha256": "00fe7986ff5f6b463e62455821146049db6f9313603938a70800d1fb69ef11a4",
    },
}


def folder() -> Path:
    path = Path(os.getenv("EIYAOPT_MODELS") or home() / "models")
    path.mkdir(parents=True, exist_ok=True)
    return path


def memory() -> float:
    """Main memory in GB."""
    if os.name == "nt":
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                (f"x{i}", ctypes.c_ulonglong) for i in range(7)
            ]

        s = Status()
        s.length = ctypes.sizeof(Status)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))
        return s.x0 / 2**30
    return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30


def _platform() -> tuple[str, str]:
    machine = platform.machine().lower()
    return sys.platform, "arm64" if machine in {"arm64", "aarch64"} else "x64"


def runtime() -> Path | None:
    """The llama-server program, if there is one."""
    given = os.getenv("EIYAOPT_LLAMA_SERVER") or shutil.which("llama-server")
    if given:
        return Path(given)
    name = "llama-server" + (".exe" if os.name == "nt" else "")
    return next(iter((home() / "runtime" / _BUILD).glob(f"**/{name}")), None)


def models() -> list[dict]:
    """GGUF files that are ready to use, ours first."""
    places = [folder(), Path.home() / ".lmstudio/models", Path.home() / ".cache/huggingface/hub"]
    places.append(Path.home() / "Library/Caches/llama.cpp")
    found, seen = [], set()
    for place in places:
        if not place.is_dir():
            continue
        for path in sorted(place.glob("**/*.gguf")):
            real = path.resolve()
            if real in seen or path.name.startswith("mmproj") or real.stat().st_size < 2**28:
                continue
            seen.add(real)
            title = CATALOG.get(path.name, {}).get("title", path.stem)
            found.append({"path": str(path), "title": title, "size": real.stat().st_size})
    return found[:100]


def catalog() -> list[dict]:
    """Models to download, the one that suits this computer marked."""
    have, best = memory(), None
    for name, m in CATALOG.items():
        if best is None and have >= m["memory"] - 0.5:
            best = name
    return [
        {"id": name, "title": m["title"], "size": m["size"], "memory": m["memory"],
         "recommended": name == best, "ready": (folder() / name).exists()}
        for name, m in CATALOG.items()
    ]  # fmt: skip


def supported() -> bool:
    return runtime() is not None or _platform() in _RUNTIMES


def _fetch(url: str, target: Path, sha256: str, report: Callable[[int], None], stop) -> Path:
    """Download with resume. The file appears under its name only after its hash was checked."""
    try:
        import httpx2 as http
    except ImportError as exc:
        raise BrainError('This needs: pip install "eiyaopt[ai]"') from exc
    part = target.with_name(target.name + ".part")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        for _ in range(5):
            done = part.stat().st_size if part.exists() else 0
            headers = {"Range": f"bytes={done}-"} if done else {}
            try:
                with http.stream(
                    "GET", url, headers=headers, follow_redirects=True, timeout=60
                ) as r:
                    if r.status_code == 416:
                        break
                    if r.status_code >= 400:
                        raise BrainError(f"The download failed with status {r.status_code}")
                    if r.status_code != 206:
                        done = 0
                    with part.open("ab" if done else "wb") as f:
                        for chunk in r.iter_bytes(2**20):
                            f.write(chunk)
                            done += len(chunk)
                            report(done)
                            if stop.is_set():
                                raise BrainError("The download was stopped")
                break
            except http.TransportError:
                sleep(2)
        else:
            raise BrainError("The download failed. Check the network and try again")
    except OSError as exc:
        raise BrainError(f"The download could not be saved: {exc.strerror}") from exc
    digest = hashlib.sha256()
    with part.open("rb") as f:
        while chunk := f.read(2**22):
            digest.update(chunk)
    if digest.hexdigest() != sha256:
        part.unlink()
        raise BrainError("The download was damaged and has been removed. Try again")
    part.replace(target)
    return target


def install_runtime(stop=None):
    if runtime():
        return
    if _platform() not in _RUNTIMES:
        raise BrainError("No local AI for this computer. Use Claude or an AI server")
    name, sha256 = _RUNTIMES[_platform()]
    place = home() / "runtime"
    archive = _fetch(
        _RELEASE + name, place / name, sha256, lambda n: None, stop or threading.Event()
    )
    fresh = place / f"{_BUILD}.new"
    shutil.rmtree(fresh, ignore_errors=True)
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            z.extractall(fresh)
    else:
        with tarfile.open(archive) as t:
            t.extractall(fresh, filter="data")
    fresh.replace(place / _BUILD)
    archive.unlink()


def download(name: str, report: Callable[[int, int], None], stop=None) -> Path:
    """Get a model from the catalog, and the program that runs it."""
    if name not in CATALOG:
        raise BrainError("This model is not in the catalog")
    m, target = CATALOG[name], folder() / name
    stop = stop or threading.Event()
    install_runtime(stop)
    if target.exists():
        return target
    if shutil.disk_usage(folder()).free < m["size"] + 2**31:
        raise BrainError("There is not enough space on the disk")
    return _fetch(m["url"], target, m["sha256"], lambda n: report(n, m["size"]), stop)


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


atexit.register(release)
