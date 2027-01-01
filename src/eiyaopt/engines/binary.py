"""Quadratic models of binary variables: QQA searches, semidefinite bounds and the race prove."""

from __future__ import annotations

import contextlib
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from time import perf_counter

from ..schema import Options, Problem, Result
from . import race, view
from .rewrite import products
from .structures import qubo, signs

_HEAD_START = 1.5  # seconds before the general solvers join
_DONE = ("optimal", "infeasible")
_SMALL = 130  # decisions for which semidefinite bounds need no help


def prove(p: Problem, s, o: Options, deadline: float, context, begin=None) -> Result:
    """Semidefinite bounds and branching, from the start or from a good plan."""
    return signs.run(
        p, s, o, deadline, start=context["start"], cancel=context["cancel"],
        emit=context["emit"], on_view=context["on_view"], begin=begin,
    )  # fmt: skip


def run(p: Problem, structure, o: Options, deadline: float, context) -> Result:
    """Small models are proven right away. Otherwise search the original variables first, then
    let semidefinite bounds and the race prove what is not too large."""
    linear, edges, _ = structure
    s = signs.recognize(p) if o.engine == "auto" else None
    if s is not None and (len(linear) <= _SMALL or not qubo.available()):
        return prove(p, s, o, deadline, context)
    n, now = len(linear), perf_counter()
    left = max(0.05, deadline - now)
    linear_proof = o.engine == "auto" and n <= 300 and len(edges) <= 4000
    provable = linear_proof or s is not None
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
    if linear_proof:
        # Linear programs are strong if almost every decision has few partners.
        share = 1 if s is None else 0.3 if len(edges) <= 3 * n else 0.05
        proof = _race(p, r, o, min(deadline, now + share * left), context)
        if proof.values:
            proof.details["trace"] = [*trace, *proof.details.get("trace", [])]
            r = proof.model_copy(update={"values": {k: proof.values[k] for k in r.values}})
    if s is None or r.status == "optimal" or stop.is_set():
        return r
    better = prove(p, s, o, deadline, context, begin=r.values)
    better.details["trace"] = [*r.details.get("trace", []), *better.details["trace"]]
    return _tighter(better, r, p.sense)


def _race(p: Problem, r: Result, o: Options, deadline: float, context) -> Result:
    """The general solvers on the linear form, from a known plan."""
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
    return race.run(q, o, deadline, **context, begin=start)


def beside(p: Problem, s, o: Options, deadline: float, context, other) -> Result:
    """Semidefinite bounds and the general solvers at the same time, for models with rows. Either
    can be much faster than the other. The first proof ends both.

    other(deadline, context) solves the model in the general way.
    """
    left = deadline - perf_counter()
    # Linear programs are strong if most decisions have few partners.
    sparse = len(p.quadratic) <= 3 * len(p.variables)
    if o.threads == 1:  # one after the other
        steps = [
            lambda until: prove(p, s, o, until, context),
            lambda until: other(until, context),
        ]
        r = steps[sparse](perf_counter() + 0.5 * left)
        return r if r.status in _DONE else _joined(p, r, steps[not sparse](deadline))
    lock, stop = threading.Lock(), threading.Event()
    best = {"objective": None, "bound": None}
    sign = 1 if p.sense == "min" else -1

    def emit(point):
        """One line of progress from two searches: the best plan and the best bound of both."""
        with lock:
            a, b = point.get("objective"), point.get("bound")
            better = a is not None and (
                best["objective"] is None or sign * a < sign * best["objective"]
            )
            closer = b is not None and (best["bound"] is None or sign * b > sign * best["bound"])
            if better:
                best["objective"] = a
            if closer:
                best["bound"] = b
            if context["emit"] and (better or closer) and best["objective"] is not None:
                x, y = best["objective"], best["bound"]
                gap = None if y is None else abs(x - y) / max(1e-10, abs(x))
                context["emit"](point | {"objective": x, "bound": y, "gap": gap})

    inner = context | {"emit": emit, "cancel": stop}

    def first() -> Result:
        r = prove(p, s, o, deadline, inner)
        if r.status in _DONE:
            stop.set()
        return r

    second = None
    with _following(context["cancel"], stop), ThreadPoolExecutor(1) as pool:
        job = pool.submit(first)
        try:
            wait([job], min(0.2 * _HEAD_START if sparse else _HEAD_START, 0.2 * left))
            if not job.done():
                second = other(deadline, inner | {"on_view": None})
        finally:
            if second is None or second.status in _DONE:
                stop.set()  # after an error as well, so that nothing keeps running
        mine = job.result()
    return _joined(p, mine, second)


def _joined(p: Problem, r: Result, other: Result | None) -> Result:
    """What two searches know together."""
    if other is None or r.status in _DONE:
        return r
    if other.status in _DONE or not r.values:
        return other
    sign = 1 if p.sense == "min" else -1
    if not other.values or sign * r.objective <= sign * other.objective:
        a = _tighter(r, other, p.sense)
    else:
        a = _tighter(other, r, p.sense)
    if a.gap is not None and a.gap <= 1e-9:
        return a.model_copy(update={"status": "optimal", "bound": a.objective, "gap": 0.0,
                                    "message": "Found the optimal solution"})  # fmt: skip
    return a


def _tighter(r: Result, other: Result, sense: str) -> Result:
    """The bound of another method, if it says more."""
    if r.status == "optimal" or other.bound is None or not r.values:
        return r
    pick = max if sense == "min" else min
    bound = other.bound if r.bound is None else pick(r.bound, other.bound)
    gap = abs(r.objective - bound) / max(1e-10, abs(r.objective))
    return r.model_copy(update={"bound": bound, "gap": gap})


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
