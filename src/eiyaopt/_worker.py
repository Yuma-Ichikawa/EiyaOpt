"""A reusable solver process. One JSON request per input line, JSON events per output line.

Isolation is the point: a native crash or a runaway solve ends this process and never the
Studio. Closing the input ends the worker, so no process outlives its parent.
"""

from __future__ import annotations

import base64
import json
import os
import queue
import sys
import tempfile
import threading
from pathlib import Path

from . import insights, landscape, report, text, workbook
from .autopilot import impact, recipe
from .autopilot.material import Table
from .export import export
from .io import read_problem
from .schema import Problem, Request, Result, loads
from .solver import recognize, solve


def analyze(p: Problem) -> dict:
    kinds = [v.kind for v in p.decisions]
    mip = any(k != "continuous" for k in kinds)
    kind = "NLP" if p.definitions else "QP" if p.quadratic else "LP"
    return {
        "variables": len(kinds),
        "integers": sum(k != "continuous" for k in kinds),
        "constraints": len(p.constraints),
        "nonzeros": sum(len(r.terms) for r in p.constraints),
        "class": ("MI" if mip else "") + kind,
        "structure": recognize(p),
    }


def read(content: str, form: str, name: str | None) -> Problem:
    if form == "text":
        return text.parse(content, name)
    if form == "json":
        data = loads(content)
        if isinstance(data, dict) and "model" in data and "variables" not in data:
            data = data["model"]
        return Problem.model_validate(data)
    if form == "xlsx":
        try:
            data = base64.b64decode(content, validate=True)
        except ValueError as exc:
            raise ValueError("The Excel file is damaged") from exc
        return workbook.read(data, name)
    if form not in ("lp", "mps", "nl"):
        raise ValueError("Supported formats: text, json, lp, mps, nl and xlsx")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / f"model.{form}"
        path.write_text(content, encoding="utf8")
        problem = read_problem(path)
    return problem.model_copy(update={"name": name}) if name else problem


def handle(request: dict, emit, cancel, view=None) -> object:
    op = request["op"]
    if op == "convert":
        p = read(request["content"], request["from"], request.get("name"))
        out = {"model": p.model_dump(), "summary": analyze(p)}
        if request.get("to"):
            out["content"] = export(p, request["to"])
        return out
    if op == "export":
        return {"content": export(Problem.model_validate(request["model"]), request["to"])}
    if op == "document":
        p = Problem.model_validate(request["model"])
        r = Result.model_validate(request["result"]) if request.get("result") else None
        lang = request.get("lang", "en")
        if request["to"] == "xlsx":
            return {"content": base64.b64encode(workbook.write(p, r, lang)).decode()}
        if r is None:
            raise ValueError("Solve the model first")
        return {"content": report.html(p, r, lang)}
    if op == "alternatives":
        p = Problem.model_validate(request["model"])
        r = Result.model_validate(request["result"])
        keys = ("count", "within", "time_limit")
        return insights.alternatives(p, r, **{k: request[k] for k in keys if k in request})
    if op == "analyze":
        return analyze(Problem.model_validate(request["model"]))
    if op == "relax":
        p = Problem.model_validate(request["model"])
        return insights.relax(p, time_limit=request.get("time_limit", 10))
    if op == "recipe":
        tables = [Table(**t) for t in request["tables"]]
        built = recipe.build(request["code"], tables, request.get("title") or "Plan")
        return {
            "model": built.problem.model_dump(),
            "summary": analyze(built.problem),
            "groups": built.groups,
            "today": built.today,
            "hollow": built.hollow,
        }
    if op == "impact":
        p = Problem.model_validate(request["model"])
        return impact.compare(p, request["values"], request.get("today"))
    if op == "landscape":
        p = Problem.model_validate(request["model"])
        return landscape.survey(p, request["values"], request.get("axes"))
    if op == "sweep":
        p = Problem.model_validate(request["model"])
        keys = ("kind", "name", "start", "stop", "steps", "time_limit")
        return insights.sweep(p, **{k: request[k] for k in keys if k in request})
    if op == "compare":
        p = Problem.model_validate(request["model"])
        return insights.compare(p, request["scenarios"], time_limit=request["time_limit"])
    if op == "solve":
        job = Request.model_validate(request["job"])
        options = job.model_dump(exclude={"model"})
        watch = view if request.get("watch") else None
        r = solve(job.model, **options, cancel=cancel, on_progress=emit, on_view=watch)
        lang = request.get("lang", "en")
        out = r.model_dump()
        out["explanation"] = insights.explain(job.model, r, lang)
        out["constraints"] = insights.rows(job.model, r.values) if r.values else []
        return out
    raise ValueError("Unknown operation")


def describe(exc: Exception) -> str:
    if hasattr(exc, "errors"):
        first = exc.errors(include_url=False, include_input=False)[0]
        where = ".".join(map(str, first["loc"]))
        return f"{where} {first['msg']}".strip()[:500]
    return str(exc)[:500] or type(exc).__name__


def main() -> int:
    # Native libraries may print. Keep the protocol on a private copy of the pipe.
    pipe = os.fdopen(os.dup(1), "w", encoding="utf8", newline="\n")
    os.dup2(2, 1)
    lock = threading.Lock()
    requests: queue.Queue = queue.Queue()
    cancel = threading.Event()

    def send(kind, data):
        line = json.dumps({"type": kind, "data": data}, ensure_ascii=False)
        with lock:
            pipe.write(line + "\n")
            pipe.flush()

    def listen():
        for raw in sys.stdin.buffer:
            message = json.loads(raw)
            if message.get("op") == "stop":
                cancel.set()
            else:
                requests.put(message)
        os._exit(0)

    threading.Thread(target=listen, daemon=True).start()
    send("ready", None)
    while True:
        request = requests.get()
        cancel.clear()
        try:
            answer = handle(
                request, lambda x: send("progress", x), cancel, lambda x: send("view", x)
            )
            send("result", answer)
        except (ValueError, TypeError, KeyError, RecursionError, OverflowError) as exc:
            send("error", describe(exc))
        except Exception as exc:  # noqa: BLE001 - report it and keep serving
            send("failure", f"{type(exc).__name__}: {exc}"[:500])


if __name__ == "__main__":
    raise SystemExit(main())
