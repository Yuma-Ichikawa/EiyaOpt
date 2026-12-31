"""The language model behind the autopilot: Claude, any OpenAI-compatible server, or a GGUF file
on this computer. All of them answer one question at a time with JSON of a given shape.
"""

from __future__ import annotations

import os
from collections.abc import Callable

from .base import BrainError, Endless
from .claude import Claude
from .compatible import Server
from .settings import (
    CLAUDE_MODELS,
    SERVERS,
    Choice,
    load_choice,
    load_key,
    save_choice,
    save_key,
)


def servers() -> list[dict]:
    """AI servers that already run on this computer."""
    try:
        import httpx2 as http
    except ImportError:
        return []
    found = []
    for url, name in SERVERS.items():
        try:
            data = http.get(f"{url}/models", timeout=0.4).json().get("data", [])
        except (http.HTTPError, ValueError, AttributeError):
            continue
        models = [str(m["id"]) for m in data if isinstance(m, dict) and "id" in m]
        if models:
            found.append({"name": name, "url": url, "models": models[:50]})
    return found


def claude_ready() -> bool:
    if (
        load_key(Choice("claude"))
        or os.getenv("ANTHROPIC_API_KEY")
        or os.getenv("ANTHROPIC_AUTH_TOKEN")
    ):
        return True
    from pathlib import Path

    return any((Path.home() / ".config/anthropic").glob("**/*.json"))


def connect(choice: Choice, on_status: Callable[[str], None] | None = None) -> Claude | Server:
    """Get an AI ready to answer. A local model is loaded first."""
    if choice.kind == "claude":
        return Claude(choice)
    if choice.kind == "server":
        return Server(choice.url, choice.model, load_key(choice))
    if choice.kind == "local":
        from .. import local

        if on_status:
            on_status("loading")
        url, key = local.serve(choice.model)
        brain = Server(url, "local", key, limit=2 * local.CONTEXT, reviews=False)
        brain.touch = local.touch
        return brain
    raise BrainError("Choose an AI in Settings first")


__all__ = [
    "CLAUDE_MODELS",
    "BrainError",
    "Choice",
    "Claude",
    "Endless",
    "Server",
    "claude_ready",
    "connect",
    "load_choice",
    "load_key",
    "save_choice",
    "save_key",
    "servers",
]
