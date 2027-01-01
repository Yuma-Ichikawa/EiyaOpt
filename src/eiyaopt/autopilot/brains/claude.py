"""Claude through the official SDK."""

from __future__ import annotations

import base64
from collections.abc import Callable
from typing import Any

from ..._extras import install
from .base import BrainError, T, _parse
from .settings import Choice, load_key


class Claude:
    """Claude through the official SDK."""

    limit = 600_000  # characters of material
    reviews = True
    drafts = False

    def __init__(self, choice: Choice):
        try:
            import anthropic
        except ImportError as exc:
            raise BrainError(f"Claude needs: {install('ai')}") from exc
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
