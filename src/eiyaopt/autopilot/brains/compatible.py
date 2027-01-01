"""Any server that speaks the OpenAI chat protocol, such as llama.cpp, Ollama or LM Studio."""

from __future__ import annotations

import json
import re
from collections.abc import Callable

from ..._extras import install
from .base import BrainError, Endless, T, _parse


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
            raise BrainError(f"This needs: {install('ai')}") from exc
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
