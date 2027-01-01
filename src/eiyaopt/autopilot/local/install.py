"""Download models and the program that runs them. Everything is pinned by hash."""

from __future__ import annotations

import hashlib
import os
import shutil
import tarfile
import threading
import zipfile
from collections.abc import Callable
from pathlib import Path
from time import sleep

from ..._extras import install
from ...jobs import home
from ..brains import BrainError
from .catalog import CATALOG, _platform, folder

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


def runtime() -> Path | None:
    """The llama-server program, if there is one."""
    given = os.getenv("EIYAOPT_LLAMA_SERVER") or shutil.which("llama-server")
    if given:
        return Path(given)
    name = "llama-server" + (".exe" if os.name == "nt" else "")
    return next(iter((home() / "runtime" / _BUILD).glob(f"**/{name}")), None)


def supported() -> bool:
    return runtime() is not None or _platform() in _RUNTIMES


def _fetch(url: str, target: Path, sha256: str, report: Callable[[int], None], stop) -> Path:
    """Download with resume. The file appears under its name only after its hash was checked."""
    try:
        import httpx2 as http
    except ImportError as exc:
        raise BrainError(f"This needs: {install('ai')}") from exc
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
