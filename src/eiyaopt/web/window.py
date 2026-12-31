"""Native dialogs for the desktop application."""

from __future__ import annotations

from fastapi import Depends, FastAPI

from .gate import Gate
from .requests import AnswerRequest, LinkRequest, SaveRequest


def mount(app: FastAPI, gate: Gate, desktop):
    # Plain functions run in a thread, so an open file dialog does not block the server.
    @app.post("/api/desktop/save", include_in_schema=False)
    def save(job=Depends(gate.accept(SaveRequest))):
        return {"saved": desktop.save(job.name, job.content, job.base64)}

    @app.post("/api/desktop/open", include_in_schema=False)
    def open_link(job=Depends(gate.accept(LinkRequest))):
        return {"opened": bool(desktop.open_link(job.url))}

    @app.post("/api/desktop/answer", include_in_schema=False)
    def answer(job=Depends(gate.accept(AnswerRequest))):
        desktop.answer(job.value)
        return {}
