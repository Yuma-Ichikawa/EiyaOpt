"""Conservative structural recognition and checked solver dispatch."""

from __future__ import annotations

import contextlib
import math
import threading
from time import perf_counter

from .engines import (
    assignment,
    balance,
    cuopt,
    graphs,
    highs,
    interval,
    knapsack,
    makespan,
    packing,
    parity,
    qubo,
    race,
    tour,
    view,
)
from .schema import Constraint, Engine, Options, Problem, Product, Result, Variable
from .verify import dot, verify

_GPU_NONZEROS = 200_000  # smaller LPs finish on the CPU before the data reaches the GPU


def _packs(p: Problem):
    """Partition disjoint integer capacity rows. Complement variables with negative weights."""
    if not p.constraints or len(p.variables) > 200_000:
        return None
    if any(r.op == "==" or not r.rhs.is_integer() for r in p.constraints):
        return None
    if any(v.kind != "binary" or v.lb != 0 or v.ub != 1 for v in p.variables):
        return None
    if not p.offset.is_integer() or any(not c.is_integer() for c in p.objective.values()):
        return None
    sign = 1 if p.sense == "max" else -1
    used = set()
    packs = []
    for r in p.constraints:
        d = 1 if r.op == "<=" else -1
        cap = int(r.rhs) * d
        items = []
        for k, a in r.terms.items():
            if not a:
                continue
            if k in used or not a.is_integer():
                return None
            used.add(k)
            w = int(a) * d
            c = sign * int(p.objective.get(k, 0))
            if w < 0:
                cap -= w
            items.append((k, abs(w), -c if w < 0 else c, w < 0))
        if cap > 10**12:
            return None
        packs.append((r.name, cap, items))
    return sign, used, packs


def _solve_packs(p, structure, deadline):
    sign, used, packs = structure
    x = {
        v.name: int(sign * p.objective.get(v.name, 0) > 0)
        for v in p.variables
        if v.name not in used
    }
    methods = set()
    loss = 0
    for row, capacity, items in packs:
        if capacity < 0:
            return Result(
                status="infeasible",
                engine="knapsack",
                message=f"Constraint {row} cannot be satisfied",
                details={"conflict_rows": [row]},
            )
        if not items:
            continue
        remaining = deadline - perf_counter()
        if remaining <= 0:
            return Result(status="limit", engine="knapsack", message="The time limit was reached")
        gains = [i[2] for i in items]
        selected, optimal, upper, method = knapsack.solve(
            [i[1] for i in items], gains, capacity, remaining
        )
        achieved = sum(c * b for c, b in zip(gains, selected, strict=True))
        if upper < achieved or (optimal and upper != achieved):
            raise RuntimeError("Inconsistent knapsack bound")
        loss += upper - achieved
        methods.add(method)
        for (k, _, _, flip), bit in zip(items, selected):
            x[k] = 1 - bit if flip else bit
    obj = int(p.offset) + sum(int(c) * x[k] for k, c in p.objective.items())
    return Result(
        status="optimal" if not loss else "feasible",
        engine="knapsack",
        values=x,
        objective=obj,
        bound=obj + sign * loss,
        gap=loss / abs(obj) if obj else (None if loss else 0.0),
        message="Found the optimal solution of the knapsack problem"
        if not loss
        else "Found a feasible solution within the time limit",
        details={"method": ",".join(sorted(methods)), "blocks": len(packs)},
    )


_SPECIAL = {
    "knapsack": (_packs, _solve_packs),
    "assignment": (assignment.recognize, assignment.run),
    "interval": (interval.recognize, interval.run),
    "balance": (balance.recognize, balance.run),
    "parity": (parity.recognize, parity.run),
    "packing": (packing.recognize, packing.run),
    "tour": (tour.recognize, tour.run),
    "coloring": (graphs.recognize_coloring, graphs.run_coloring),
    "makespan": (makespan.recognize, makespan.run),
    "stable": (graphs.recognize_stable, graphs.run_stable),
}


def _linearize_products(p: Problem):
    """Replace products that contain a binary variable by their exact linear envelope."""
    if not p.quadratic:
        return p, False
    kinds = {v.name: v for v in p.variables}
    terms = dict(p.objective)
    variables, rows, rest = list(p.variables), list(p.constraints), []
    taken = {v.name for v in p.variables} | {r.name for r in p.constraints}
    merged: dict[tuple[str, str], float] = {}
    for q in p.quadratic:
        key = (q.a, q.b) if q.a <= q.b else (q.b, q.a)
        merged[key] = merged.get(key, 0.0) + q.c
    for (a, b), c in merged.items():
        if not c:
            continue
        x, y = kinds[a], kinds[b]
        if x.kind != "binary" and y.kind == "binary":
            x, y = y, x
        if x.kind != "binary":
            rest.append(Product(a=a, b=b, c=c))
            continue
        if x is y:  # x * x == x for a binary variable
            terms[a] = terms.get(a, 0.0) + c
            continue
        lo, hi = y.lb, y.ub
        if lo is None or hi is None:
            raise ValueError(f"{y.name}: a product with a binary variable needs finite bounds")
        z = f"{x.name}·{y.name}"
        while z in taken:
            z += "·"
        taken.add(z)
        # z = x * y for x in {0, 1} and lo <= y <= hi
        variables.append(
            Variable(
                name=z,
                kind="integer" if y.kind != "continuous" else "continuous",
                lb=min(lo, 0.0),
                ub=max(hi, 0.0),
            )
        )
        terms[z] = c
        for label, coefficients, op, rhs in (
            ("a", {z: 1.0, x.name: -hi}, "<=", 0.0),
            ("b", {z: 1.0, x.name: -lo}, ">=", 0.0),
            ("c", {z: 1.0, y.name: -1.0, x.name: -lo}, "<=", -lo),
            ("d", {z: 1.0, y.name: -1.0, x.name: -hi}, ">=", -hi),
        ):
            name = f"{z}#{label}"
            while name in taken:
                name += "#"
            taken.add(name)
            rows.append(Constraint(name=name, terms=coefficients, op=op, rhs=rhs))
    return (
        Problem(
            name=p.name,
            sense=p.sense,
            variables=variables,
            constraints=rows,
            objective={k: c for k, c in terms.items() if c},
            quadratic=rest,
            offset=p.offset,
        ),
        True,
    )


def _blocks(p: Problem) -> list[Problem] | None:
    """Split a model whose constraints fall into independent groups of variables."""
    if p.quadratic or len(p.constraints) < 2:
        return None
    parent = {v.name: v.name for v in p.variables}

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for r in p.constraints:
        names = [k for k, c in r.terms.items() if c]
        if not names:
            return None
        root = find(names[0])
        for k in names[1:]:
            other = find(k)
            if other != root:
                parent[other] = root
    groups: dict[str, list] = {}
    for v in p.variables:
        groups.setdefault(find(v.name), []).append(v)
    if len(groups) < 2 or len(groups) > 5000:
        return None
    rows: dict[str, list] = {}
    for r in p.constraints:
        rows.setdefault(find(next(k for k, c in r.terms.items() if c)), []).append(r)
    if len(rows) < 2:
        return None
    parts = []
    for key, members in groups.items():
        names = {v.name for v in members}
        parts.append(
            p.model_copy(
                update={
                    "variables": members,
                    "constraints": rows.get(key, []),
                    "objective": {k: c for k, c in p.objective.items() if k in names}
                    if len(groups) < 50
                    else {v.name: p.objective[v.name] for v in members if v.name in p.objective},
                    "offset": 0.0,
                }
            )
        )
    return sorted(parts, key=lambda q: (len(q.constraints), len(q.variables)))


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


def _solve_blocks(p: Problem, parts, o: Options, deadline, context):
    """Solve independent parts one by one. The bounds add up exactly."""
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
        r = _dispatch(part, o, deadline if last else share, inner, split=False)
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
    values = {v.name: values[v.name] for v in p.variables}
    objective = dot(p.objective, values, p.offset)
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


def recognize(p: Problem) -> str | None:
    """Name of the special structure that auto would use, if any."""
    if p.quadratic:
        return "qubo" if qubo.recognize(p) else None
    return next((k for k, (find, _) in _SPECIAL.items() if find(p) is not None), None)


def _solve_qubo(p: Problem, structure, o: Options, deadline: float, context) -> Result:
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
    q, _ = _linearize_products(p)
    names = {v.name for v in p.variables}
    products = {c.name.rsplit("#", 1)[0]: c for c in q.constraints if c.name.endswith("#d")}
    start = []
    for v in q.variables:
        if v.name in names:
            start.append(r.values[v.name])
        else:
            a, b = (k for k in products[v.name].terms if k != v.name)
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


def _dispatch(p: Problem, o: Options, deadline: float, context, *, split=True):
    fallback, begin = None, None
    if not p.quadratic:
        for key, (find, run) in _SPECIAL.items():
            if o.engine not in ("auto", key):
                continue
            structure = find(p)
            if structure is None:
                if o.engine == key:
                    raise ValueError(
                        f"This model does not have the structure that {key} needs. Choose auto"
                    )
                continue
            options = {}
            if key == "tour":
                options = {k: context[k] for k in ("cancel", "emit")} | {"threads": o.threads}
            if key == "coloring":
                options = {"cancel": context["cancel"], "threads": o.threads}
            try:
                return run(p, structure, deadline, **options)
            except knapsack.Unsupported as e:
                if o.engine != "auto":
                    raise
                fallback, begin = str(e), e.start
    elif o.engine in _SPECIAL:
        raise ValueError(f"{o.engine} does not support quadratic objectives")
    mip = any(v.kind != "continuous" for v in p.variables)
    if split and o.engine in ("auto", "portfolio") and mip:
        parts = _blocks(p)
        if parts:
            return _solve_blocks(p, parts, o, deadline, context)
    if o.engine == "cuopt" and not cuopt.available():
        raise ValueError("cuopt needs an NVIDIA GPU and the cuopt package")
    if o.engine == "cpsat":
        r = race.run_cpsat(p, o, deadline, **context)
    elif o.engine != "highs" and mip and not p.quadratic:
        if begin:
            begin = [begin[v.name] for v in p.variables]
        r = race.run(p, o, deadline, **context, begin=begin)
    else:
        r = None
        large = sum(len(q.terms) for q in p.constraints) >= _GPU_NONZEROS
        if not mip and not p.quadratic and (o.engine == "cuopt" or o.engine == "auto" and large):
            r = cuopt.solve_lp(p, o, deadline) if cuopt.available() else None
        r = r or highs.run(p, o, deadline, **context)
    if fallback:
        r.details["fallback"] = fallback
    return r


def solve(
    model: Problem | dict,
    *,
    engine: Engine = "auto",
    time_limit: float = 30,
    relative_gap: float = 0,
    seed: int = 0,
    threads: int = 0,
    on_progress=None,
    on_view=None,
    cancel=None,
) -> Result:
    """Solve a model and independently check every returned incumbent.

    on_progress receives a dictionary for each better solution or bound. on_view receives what
    a picture of the search needs: nodes of a branch and cut tree if eiyaopt[scip] is
    installed, and the relaxed variables of QQA on quadratic binary models. Setting the
    threading.Event passed as cancel stops the search and returns the best solution so far.
    """
    start = perf_counter()
    o = Options(
        engine=engine,
        time_limit=time_limit,
        relative_gap=relative_gap,
        seed=seed,
        threads=threads,
    )
    p = Problem.model_validate(model)
    context = {"start": start, "cancel": cancel, "emit": on_progress, "on_view": on_view}
    q, lifted = p, False
    structure = qubo.recognize(p) if o.engine in ("auto", "qubo") else None
    if structure is not None and qubo.available():
        r = _solve_qubo(p, structure, o, start + o.time_limit, context)
    elif o.engine == "qubo":
        if structure is not None:
            raise ValueError(f"qubo needs QQA. Install it with {qubo.INSTALL}")
        raise ValueError(
            "qubo needs a model with products of binary variables and no constraints"
        )
    else:
        q, lifted = _linearize_products(p)
        r = _dispatch(q, o, start + o.time_limit, context)
        if structure is not None and r.status != "optimal":
            r.details["hint"] = (
                f"QQA finds much better solutions for large models of this kind: {qubo.INSTALL}"
            )
    if r.status in ("optimal", "feasible"):
        values = r.values
        if lifted:
            values = {v.name: values[v.name] for v in p.variables}
        check = verify(p, values)
        exact = r.engine in _SPECIAL and not lifted
        slack = 1e-6 * max(1.0, abs(r.objective or 0)) if p.quadratic else 1e-6
        agrees = (
            check.objective == r.objective
            if exact
            else (
                check.objective is not None
                and r.objective is not None
                and math.isclose(check.objective, r.objective, rel_tol=1e-9, abs_tol=slack)
            )
        )
        if not check.valid or not agrees:
            r = Result(
                status="error",
                engine=r.engine,
                message="The solution failed verification on the original model. Check the units of the coefficients",
                details={"violations": check.violations, "reported_objective": r.objective},
            )
        else:
            update = {"objective": check.objective, "values": values}
            if r.status == "optimal" and not exact:
                update["bound"] = check.objective
            r = r.model_copy(update=update)
            r.details["max_violation"] = check.max_violation
            r.details["verified"] = True
    return r.model_copy(update={"elapsed": perf_counter() - start})
