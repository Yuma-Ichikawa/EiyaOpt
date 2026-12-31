"""The language model behind the autopilot: Claude, any OpenAI-compatible server, or a GGUF file
on this computer. All of them answer one question at a time with JSON of a given shape.
"""

from __future__ import annotations

import base64
import json
import os
import re
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ValidationError

from ..jobs import home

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
T = TypeVar("T", bound=BaseModel)
_session_keys: dict[str, str] = {}


class BrainError(RuntimeError):
    """Something a person can fix: a missing key, no connection, a model that is too small."""


class Endless(BrainError):
    """The answer did not come to an end. Small models get caught in loops now and then."""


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
    except Exception:  # noqa: BLE001
        return ""


def _parse(text: str, shape: type[T]) -> T:
    try:
        return shape.model_validate_json(text)
    except ValidationError:
        pass
    # Some servers ignore the schema and wrap the object in prose or a code block.
    start, end = text.find("{"), text.rfind("}")
    try:
        return shape.model_validate_json(text[start : end + 1])
    except ValidationError:
        raise BrainError("The AI did not answer in the expected form. Try again") from None


class Claude:
    """Claude through the official SDK."""

    limit = 600_000  # characters of material
    reviews = True
    drafts = False

    def __init__(self, choice: Choice):
        try:
            import anthropic
        except ImportError as exc:
            raise BrainError('Claude needs: pip install "eiyaopt[ai]"') from exc
        self.sdk, self.model = anthropic, choice.model or "claude-opus-5-6"
        key = load_key(choice)
        try:
            # Without a key the SDK looks for ANTHROPIC_API_KEY or an "ant auth login" profile.
            self.client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
        except anthropic.AnthropicError as exc:
            raise BrainError("Claude needs an API key. Add it in Settings") from exc
        self.system, self.messages = "", []

    def start(self, system: str):
        self.system, self.messages = system, []

    def ask(
        self,
        text: str,
        shape: type[T] | None,
        *,
        step="",
        again=False,
        images=(),
        on_text: Callable | None = None,
    ) -> T | str:
        content: list[Any] = [
            {
                "type": "image",
                "source": {
                    "type": "base64",
                    "media_type": kind,
                    "data": base64.b64encode(data).decode(),
                },
            }
            for _, kind, data in images
        ]
        self.messages.append(
            {"role": "user", "content": [*content, {"type": "text", "text": text}]}
        )
        form = {}
        if shape:
            form = {"format": {"type": "json_schema", "schema": shape.model_json_schema()}}
        options: dict[str, Any] = {}
        if not self.model.startswith("claude-haiku"):
            options = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        a = self.sdk
        try:
            for attempt in (1, 2):
                with self.client.beta.messages.stream(
                    model=self.model,
                    max_tokens=32000,
                    system=self.system,
                    messages=self.messages,
                    cache_control={"type": "ephemeral"},
                    thinking={"type": "adaptive"},
                    output_config={"effort": "medium", **form},
                    **options,
                ) as stream:
                    for piece in stream.text_stream:
                        if on_text:
                            on_text(piece)
                    reply = stream.get_final_message()
                if reply.stop_reason != "schema_enforcement_failed" or attempt == 2:
                    break
        except (a.AuthenticationError, a.PermissionDeniedError) as exc:
            raise BrainError("Claude did not accept the API key. Check it in Settings") from exc
        except a.NotFoundError as exc:
            raise BrainError("This Claude model is not available to your account") from exc
        except a.RateLimitError as exc:
            raise BrainError("Claude is busy or your limit is reached. Try again later") from exc
        except a.APIConnectionError as exc:
            raise BrainError("No connection to Claude. Check the network") from exc
        except a.APIStatusError as exc:
            raise BrainError(f"Claude reported a problem: {exc.message}"[:300]) from exc
        except (TypeError, a.AnthropicError) as exc:
            # Raised before sending when no credential was found.
            raise BrainError("Claude needs an API key. Add it in Settings") from exc
        if reply.stop_reason == "refusal":
            raise BrainError("The AI declined this request")
        if reply.stop_reason != "end_turn":
            raise BrainError("The AI did not finish its answer. Try again")
        self.messages.append({"role": "assistant", "content": reply.content})
        answer = next((b.text for b in reversed(reply.content) if b.type == "text"), "")
        return _parse(answer, shape) if shape else answer


class Server:
    """Any server that speaks the OpenAI chat protocol, such as llama.cpp, Ollama or LM Studio."""

    def __init__(self, url: str, model: str, key="", *, limit=200_000, reviews=True):
        self.thinks: set[str] = set()  # steps in which a local model thinks first
        self.log: list[dict] = []  # step, tokens and speed of every answer
        self.url, self.model, self.key, self.limit = url.rstrip("/"), model, key, limit
        self.reviews = reviews
        self.drafts = not reviews  # small models write the model twice instead
        self.touch: Callable[[], None] = lambda: None  # keeps a local model in memory
        self.messages: list[dict] = []

    def start(self, system: str):
        self.messages = [{"role": "system", "content": system}]

    def ask(
        self,
        text: str,
        shape: type[T] | None,
        *,
        step="",
        again=False,
        images=(),
        on_text: Callable | None = None,
    ) -> T | str:
        try:
            import httpx2 as http
        except ImportError as exc:
            raise BrainError('This needs: pip install "eiyaopt[ai]"') from exc
        if images:
            raise BrainError("This AI cannot read pictures. Paste the table as text")
        self.messages.append({"role": "user", "content": text})
        self.touch()
        body = {
            "model": self.model,
            "messages": self.messages,
            "stream": True,
        }
        if shape:
            schema = {"name": shape.__name__, "strict": True, "schema": shape.model_json_schema()}
            body["response_format"] = {"type": "json_schema", "json_schema": schema}
        think = step in self.thinks and not again
        if self.url.startswith("http://127.0.0.1"):
            body |= {
                "temperature": 0.6 if think else 0.3,
                "max_tokens": 3500,
                "chat_template_kwargs": {
                    "enable_thinking": think,
                    "reasoning_effort": "medium" if think else "low",
                },
            }
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        pieces, reason = [], None
        try:
            with http.stream(
                "POST", f"{self.url}/chat/completions", json=body, headers=headers,
                timeout=http.Timeout(15, read=600),
            ) as r:  # fmt: skip
                if r.status_code >= 400:
                    r.read()
                    if r.status_code in (401, 403):
                        raise BrainError("The AI server did not accept the key")
                    raise BrainError(f"The AI server reported {r.status_code}: {r.text}"[:300])
                for line in r.iter_lines():
                    self.touch()
                    if not line.startswith("data:") or line.strip() == "data: [DONE]":
                        continue
                    event = json.loads(line[5:])
                    if "timings" in event:
                        self.log.append({"step": step, **event["timings"]})
                    for choice in event.get("choices", ()):
                        delta = choice.get("delta") or {}
                        piece = delta.get("content")
                        reason = choice.get("finish_reason") or reason
                        if on_text and (thought := delta.get("reasoning_content")):
                            on_text(thought)
                        if piece:
                            pieces.append(piece)
                            if on_text:
                                on_text(piece)
        except (http.HTTPError, http.InvalidURL) as exc:
            raise BrainError(f"No answer from the AI server at {self.url}") from exc
        if reason == "length":
            self.messages.pop()
            raise Endless("The task is too long for this AI. Choose a larger model")
        reply = "".join(pieces)
        self.messages.append({"role": "assistant", "content": reply})
        answer = re.sub(r"^\s*<think>.*?</think>", "", reply, flags=re.DOTALL)
        return _parse(answer, shape) if shape else answer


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
        from . import local

        if on_status:
            on_status("loading")
        url, key = local.serve(choice.model)
        brain = Server(url, "local", key, limit=2 * local.CONTEXT, reviews=False)
        brain.touch = local.touch
        return brain
    raise BrainError("Choose an AI in Settings first")
