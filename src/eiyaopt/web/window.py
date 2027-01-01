"""What the desktop application adds: native dialogs, and a place to keep the work."""

from __future__ import annotations

from fastapi import Depends, FastAPI

from .gate import Gate
from .requests import AnswerRequest, LinkRequest, SaveRequest, StateRequest


def mount(app: FastAPI, gate: Gate, desktop):
    # Plain functions run in a thread, so an open file dialog does not block the server.
    @app.post("/api/desktop/save", include_in_schema=False)
    def save(job=Depends(gate.accept(SaveRequest))):
        return {"saved": desktop.save(job.name, job.content, job.base64)}

    @app.get("/api/desktop/state", include_in_schema=False, dependencies=[Depends(gate.guard)])
    def recall():
        return {"content": desktop.recall()}

    @app.post("/api/desktop/state", include_in_schema=False)
    def keep(job=Depends(gate.accept(StateRequest))):
        desktop.keep(job.content)
        return {}

    @app.post("/api/desktop/open", include_in_schema=False)
    def open_link(job=Depends(gate.accept(LinkRequest))):
        return {"opened": bool(desktop.open_link(job.url))}

    @app.post("/api/desktop/answer", include_in_schema=False)
    def answer(job=Depends(gate.accept(AnswerRequest))):
        desktop.answer(job.value)
        return {}
