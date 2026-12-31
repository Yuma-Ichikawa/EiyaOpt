"""Models that suit this computer, and models that are already on it."""

from __future__ import annotations

import os
import platform
import sys
from pathlib import Path

from ...jobs import home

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
