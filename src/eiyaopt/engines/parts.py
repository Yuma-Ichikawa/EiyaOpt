"""Independent parts of a model, solved one by one."""

from __future__ import annotations

import math
from time import perf_counter

from ..schema import Options, Problem, Result
from ..verify import evaluate


def _whole(point: dict, value: float, bound: float) -> dict:
    """Progress of the last part, stated for the complete model."""
    out = dict(point)
    if point["objective"] is not None:
        out["objective"] = point["objective"] + value
    if point["bound"] is not None:
        out["bound"] = point["bound"] + bound if math.isfinite(bound) else None
    if out["objective"] is None or out["bound"] is None:
        out["gap"] = None
    else:
        out["gap"] = abs(out["objective"] - out["bound"]) / max(1e-10, abs(out["objective"]))
    return out


def run(p: Problem, parts, o: Options, deadline, context, solve):
    """Solve every part with solve(part, options, deadline, context). The bounds add up."""
    values, engines = {}, {}
    trace: list[dict] = []
    found, limit = p.offset, p.offset  # value and bound of the parts that are done
    loss, open_blocks = 0.0, 0
    pending = None
    for i, part in enumerate(parts):
        now = perf_counter()
        # Early finishers leave their share of the time budget to the larger blocks.
        share = now + max(0.0, deadline - now) / min(len(parts) - i, 8)
        last = i == len(parts) - 1
        # A plan for the whole model exists only once the last, largest part has one.
        inner = context | {"emit": None, "on_view": context["on_view"] if last else None}
        if last and pending is None and context["emit"]:
            inner["emit"] = lambda q, a=found, b=limit: context["emit"](_whole(q, a, b))
        r = solve(part, o, deadline if last else share, inner)
        if last and pending is None:
            trace = [_whole(q, found, limit) for q in r.details.get("trace", [])]
        engines[r.engine] = engines.get(r.engine, 0) + 1
        if r.status == "infeasible":
            r.details["blocks"] = len(parts)
            return r
        if r.status not in ("optimal", "feasible"):
            pending = r
            continue
        values.update(r.values)
        found += r.objective
        limit += (
            r.objective if r.status == "optimal" else math.inf if r.bound is None else r.bound
        )
        if r.status == "feasible":
            open_blocks += 1
            loss = math.inf if r.bound is None else loss + abs(r.objective - r.bound)
    details = {"blocks": len(parts), "engines": engines}
    if trace:
        details["trace"] = trace
    if pending is not None:
        pending.details.update(details)
        return pending
    values = {v.name: values[v.name] for v in p.decisions}
    objective = evaluate(p, values)
    sign = 1 if p.sense == "max" else -1
    known = math.isfinite(loss)
    return Result(
        status="feasible" if open_blocks else "optimal",
        engine="decomposition",
        values=values,
        objective=objective,
        bound=objective + sign * loss if open_blocks and known else None if loss else objective,
        gap=(loss / abs(objective) if objective and known else None) if loss else 0.0,
        message=f"Found a feasible solution by solving {len(parts)} independent parts"
        if open_blocks
        else f"Found the optimal solution by solving {len(parts)} independent parts",
        details=details,
    )
