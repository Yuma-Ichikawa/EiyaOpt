"""A reusable solver process. One JSON request per input line, JSON events per output line.

Isolation is the point: a native crash or a runaway solve ends this process and never the
Studio. Closing the input ends the worker, so no process outlives its parent.
"""

from __future__ import annotations

import base64
import json
import os
import queue
import tempfile
import threading
from pathlib import Path

from . import calendars, insights, landscape, report, text, workbook
from .autopilot import impact, recipe
from .autopilot.material import Table
from .export import export
from .io import read_problem
from .schema import Problem, Request, Result, loads
from .solver import recognize, solve
from .verify import verify


def analyze(p: Problem, lang: str = "en") -> dict:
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
        "advice": insights.advise(p, lang),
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


def _model(request: dict) -> Problem:
    return Problem.model_validate(request["model"])


def _some(request: dict, *keys: str) -> dict:
    """The options of a request that were given."""
    return {k: request[k] for k in keys if request.get(k) is not None}


def _convert(request: dict):
    p = read(request["content"], request["from"], request.get("name"))
    out = {"model": p.model_dump(), "summary": analyze(p)}
    if request.get("to"):
        out["content"] = export(p, request["to"])
    return out


def _document(request: dict):
    p = _model(request)
    r = Result.model_validate(request["result"]) if request.get("result") else None
    lang = request.get("lang", "en")
    if request["to"] == "ics":
        if r is None or not r.values:
            raise ValueError("Solve the model first")
        return {"content": calendars.ics(p, r.values)}
    if request["to"] == "xlsx":
        return {"content": base64.b64encode(workbook.write(p, r, lang)).decode()}
    if r is None:
        raise ValueError("Solve the model first")
    return {"content": report.html(p, r, lang)}


def _alternatives(request: dict):
    r = Result.model_validate(request["result"])
    return insights.alternatives(
        _model(request), r, **_some(request, "count", "within", "time_limit")
    )


def _recipe(request: dict):
    tables = [Table(**t) for t in request["tables"]]
    built = recipe.build(request["code"], tables, request.get("title") or "Plan")
    return {
        "model": built.problem.model_dump(),
        "summary": analyze(built.problem),
        "groups": built.groups,
        "today": built.today,
        "hollow": built.hollow,
    }


def _sweep(request: dict):
    keys = ("kind", "name", "start", "stop", "steps", "time_limit")
    return insights.sweep(_model(request), **_some(request, *keys))


def _tradeoff(request: dict):
    return insights.tradeoff(
        _model(request), request.get("goal"), **_some(request, "points", "time_limit")
    )


def _replan(request: dict):
    p, old = _model(request), request["old"]
    if request.get("curve"):
        return insights.closeness(p, old, **_some(request, "points", "time_limit"))
    r = insights.replan(p, old, **_some(request, "within", "time_limit"))
    return _explained(p, r, request.get("lang", "en"))


def _safety(request: dict):
    p, spread = _model(request), request.get("spread", 0.05)
    out = {"levels": insights.price_of_safety(p, spread=spread, **_some(request, "time_limit"))}
    if request.get("values"):
        out["now"] = insights.stress(p, request["values"], spread=spread)
    return out


def _why(request: dict):
    r = Result.model_validate(request["result"])
    keys = ("value", "time_limit", "lang")
    return insights.why_not(_model(request), r, request["name"], **_some(request, *keys))


def _check(request: dict):
    """A plan from elsewhere, judged like one of the solver."""
    p, values = _model(request), request["values"]
    plan = {v.name: values[v.name] for v in p.decisions if v.name in values}
    check = verify(p, plan)
    if not check.valid:
        raise ValueError(f"This plan breaks a limit: {check.violations[0]}")
    bound, gap = request.get("bound"), None
    if bound is not None:
        gap = abs(check.objective - bound) / max(1e-10, abs(check.objective))
    proven = gap is not None and gap <= 1e-9 and not p.goals
    r = Result(
        status="optimal" if proven else "feasible",
        engine="given",
        objective=check.objective,
        values=plan,
        bound=bound,
        gap=gap,
        details={"verified": True, "max_violation": check.max_violation},
    )
    return _explained(p, r, request.get("lang", "en"))


# Every question about a model that a process answers without reporting progress.
_ANSWERS = {
    "convert": _convert,
    "export": lambda q: {"content": export(_model(q), q["to"])},
    "document": _document,
    "alternatives": _alternatives,
    "check": _check,
    "analyze": lambda q: analyze(_model(q), q.get("lang", "en")),
    "relax": lambda q: insights.relax(_model(q), time_limit=q.get("time_limit", 10)),
    "recipe": _recipe,
    "impact": lambda q: impact.compare(_model(q), q["values"], q.get("today")),
    "landscape": lambda q: landscape.survey(_model(q), q["values"], q.get("axes")),
    "sweep": _sweep,
    "compare": lambda q: insights.compare(_model(q), q["scenarios"], time_limit=q["time_limit"]),
    "tradeoff": _tradeoff,
    "replan": _replan,
    "safety": _safety,
    "why": _why,
}


def _explained(p: Problem, r: Result, lang: str) -> dict:
    out = r.model_dump()
    out["explanation"] = insights.explain(p, r, lang)
    out["constraints"] = insights.rows(p, r.values) if r.values else []
    out["advice"] = insights.advise(p, lang)
    out["picture"] = insights.picture(p, r.values)
    out["calendar"] = bool(r.values and calendars.events(p, r.values, calendars.next_monday()))
    return out


def handle(request: dict, emit, cancel, view=None) -> object:
    op = request["op"]
    if op in _ANSWERS:
        return _ANSWERS[op](request)
    if op != "solve":
        raise ValueError("Send one JSON object per line, with an operation such as solve in “op”")
    job = Request.model_validate(request["job"])
    options = job.model_dump(exclude={"model"})
    watch = view if request.get("watch") else None
    r = solve(job.model, **options, cancel=cancel, on_progress=emit, on_view=watch)
    return _explained(job.model, r, request.get("lang", "en"))


def describe(exc: Exception) -> str:
    if hasattr(exc, "errors"):
        first = exc.errors(include_url=False, include_input=False)[0]
        where = ".".join(map(str, first["loc"]))
        return f"{where} {first['msg']}".strip()[:500]
    return str(exc)[:500] or type(exc).__name__


def main() -> int:
    # Native libraries may print. Keep the protocol on private copies of the pipes. This also
    # matters for the input: on Windows, loading a library waits for a read of standard input.
    pipe = os.fdopen(os.dup(1), "w", encoding="utf8", newline="\n")
    os.dup2(2, 1)
    source = os.fdopen(os.dup(0), "rb")
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)
    os.close(nothing)
    lock = threading.Lock()
    requests: queue.Queue = queue.Queue()
    cancel = threading.Event()

    def send(kind, data):
        line = json.dumps({"type": kind, "data": data}, ensure_ascii=False)
        with lock:
            pipe.write(line + "\n")
            pipe.flush()

    def listen():
        for raw in source:
            try:
                message = json.loads(raw)
                op = message["op"]
            except (ValueError, KeyError, TypeError):
                message, op = {"op": "unreadable"}, None  # answered in its turn
            if op == "stop":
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
