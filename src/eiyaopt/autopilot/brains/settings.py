"""Which assistant to use. Keys go to the key store of the system and never into a file."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from typing import Literal

from ...jobs import home

CLAUDE_MODELS = {
    "claude-opus-5-6": "Claude Opus 5.6",
    "claude-sonnet-5-6": "Claude Sonnet 5.6",
    "claude-haiku-5-5": "Claude Haiku 5.5",
}


SERVERS = {
    "http://127.0.0.1:11434/v1": "Ollama",
    "http://127.0.0.1:1234/v1": "LM Studio",
    "http://127.0.0.1:8080/v1": "llama.cpp",
}


_SERVICE = "EiyaOpt"


_session_keys: dict[str, str] = {}


@dataclass
class Choice:
    kind: Literal["none", "claude", "server", "local"] = "none"
    model: str = ""
    url: str = ""

    @property
    def private(self) -> bool:
        """Whether nothing leaves this computer."""
        host = re.sub(r"^https?://", "", self.url).split("/")[0].rsplit(":", 1)[0]
        return self.kind == "local" or (
            self.kind == "server" and host in {"127.0.0.1", "localhost", "[::1]"}
        )

    @property
    def label(self) -> str:
        if self.kind == "claude":
            return CLAUDE_MODELS.get(self.model, self.model)
        return re.sub(r"\.gguf$", "", re.split(r"[\\/]", self.model)[-1])


# Settings. Keys go to the key store of the system and never into a file.


def load_choice() -> Choice:
    try:
        saved = json.loads((home() / "ai.json").read_text(encoding="utf8"))
        return Choice(**{k: str(saved[k]) for k in ("kind", "model", "url") if k in saved})
    except (OSError, ValueError, TypeError):
        return Choice()


def save_choice(choice: Choice):
    (home() / "ai.json").write_text(json.dumps(asdict(choice)), encoding="utf8")


def _account(choice: Choice) -> str:
    return "claude" if choice.kind == "claude" else choice.url


def save_key(choice: Choice, key: str) -> bool:
    """Whether the key survives a restart. Without a key store it lasts for this session."""
    account = _account(choice)
    _session_keys[account] = key
    try:
        import keyring

        if key:
            keyring.set_password(_SERVICE, account, key)
        else:
            keyring.delete_password(_SERVICE, account)
        return True
    except Exception:  # noqa: BLE001 - no key store on this system
        return False


def load_key(choice: Choice) -> str:
    account = _account(choice)
    if account in _session_keys:
        return _session_keys[account]
    try:
        import keyring

        return keyring.get_password(_SERVICE, account) or ""
    except Exception:  # noqa: BLE001 - no key store on this system
        return ""
