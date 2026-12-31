"""Quadratic models of binary variables: QQA searches, and the race proves small ones."""

from __future__ import annotations

import contextlib
import threading
from time import perf_counter

from ..schema import Options, Problem, Result
from . import race, view
from .rewrite import products
from .structures import qubo


def run(p: Problem, structure, o: Options, deadline: float, context) -> Result:
    """Search the original variables first. Then let the race prove models that are small."""
    linear, edges, _ = structure
    n, now = len(linear), perf_counter()
    left = max(0.05, deadline - now)
    provable = o.engine == "auto" and n <= 300 and len(edges) <= 4000
    until = now + (min(0.1 * left, 0.05 + n / 400) if provable else left)
    trace = []
    sign = 1 if p.sense == "min" else -1

    def report(energy, who):
        point = {
            "t": round(perf_counter() - context["start"], 4),
            "objective": sign * energy + p.offset,
            "bound": None,
            "gap": None,
            "source": who,
        }
        trace.append(point)
        if context["emit"]:
            context["emit"](point)

    show = context["on_view"]
    picture = view.Population(show, context["start"], n) if show else None
    stop = threading.Event()
    with _following(context["cancel"], stop):
        x, details = qubo.search(
            structure, until, threads=o.threads, seed=o.seed, stop=stop, report=report,
            picture=picture,
        )  # fmt: skip
    r = qubo.heuristic_result(p, x, {"trace": trace, "products": len(edges), **details})
    if not provable or stop.is_set():
        return r
    q, _ = products.linearize(p)
    names = {v.name for v in p.variables}
    envelope = {c.name.rsplit("#", 1)[0]: c for c in q.constraints if c.name.endswith("#d")}
    start = []
    for v in q.variables:
        if v.name in names:
            start.append(r.values[v.name])
        else:
            a, b = (k for k in envelope[v.name].terms if k != v.name)
            start.append(r.values[a] * r.values[b])
    proof = race.run(q, o, deadline, **context, begin=start)
    if not proof.values:
        return r
    proof.details["trace"] = [*trace, *proof.details.get("trace", [])]
    return proof.model_copy(update={"values": {k: proof.values[k] for k in r.values}})


@contextlib.contextmanager
def _following(source, target):
    """Set target as soon as source is set."""
    done = threading.Event()

    def watch():
        while not done.wait(0.02):
            if source.is_set():
                target.set()

    if source is not None:
        threading.Thread(target=watch, daemon=True).start()
    try:
        yield
    finally:
        done.set()
