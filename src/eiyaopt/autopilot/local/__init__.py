"""Run a language model on this computer with llama.cpp. Everything downloaded is pinned by hash."""

from __future__ import annotations

import atexit

from .catalog import CATALOG, catalog, memory, models
from .install import download, install_runtime, runtime, supported
from .service import CONTEXT, keep, release, serve, touch, warm

atexit.register(release)

__all__ = [
    "CATALOG",
    "CONTEXT",
    "catalog",
    "download",
    "install_runtime",
    "keep",
    "memory",
    "models",
    "release",
    "runtime",
    "serve",
    "supported",
    "touch",
    "warm",
]
