"""Choose a method for a model, run it, and check what it returns."""

from __future__ import annotations

import math
from collections.abc import Mapping
from time import perf_counter

from .engines import binary, goals, parts, race
from .engines.rewrite import blocks, functions, products
from .engines.solvers import cuopt, highs, selection, spatial
from .engines.structures import SPECIAL, knapsack, qubo, recognize, signs
from .schema import Engine, Options, Problem, Result
from .verify import evaluate, verify

_GPU_NONZEROS = 200_000  # smaller LPs finish on the CPU before the data reaches the GPU
_GENERAL = ("auto", "portfolio", "spatial")  # methods that accept nonlinear functions


def _special(p: Problem, o: Options, deadline: float, context):
    """The answer of a method for a known structure, or why it gave up and where it stopped."""
    for key, (find, run) in SPECIAL.items():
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
        if key in ("location", "routes"):

            def solve_rest(q: Problem, begin, until, emit):
                inner = context | {"emit": emit, "on_view": None}
                small = o.model_copy(update={"engine": "auto", "relative_gap": 0.0})
                plan = None if begin is None else [begin[v.name] for v in q.variables]
                return race.run(q, small, until, **inner, begin=plan)

            options = {"emit": context["emit"], "solve_rest": solve_rest}
            if key == "routes":
                options |= {"cancel": context["cancel"], "threads": o.threads}
        if key == "coloring":
            options = {"cancel": context["cancel"], "threads": o.threads}
        try:
            return run(p, structure, deadline, **options), None
        except knapsack.Unsupported as e:
            if o.engine != "auto":
                raise
            return None, e
    return None, None


def _curved(p: Problem, o: Options, deadline: float, context) -> Result:
    """Nonlinear functions and nonconvex products: a search over boxes."""
    if o.engine not in _GENERAL:
        raise ValueError(f"{o.engine} does not support this nonlinear model. Choose auto")
    return spatial.run(p, o, deadline, **context)


def _integer(p: Problem, o: Options, deadline: float, context, begin=None) -> Result:
    if o.engine == "cpsat":
        return race.run_cpsat(p, o, deadline, **context)
    if o.engine == "eiya":
        return race.run_eiya(p, o, deadline, **context)
    if o.engine == "highs":
        return highs.run(p, o, deadline, **context)
    if begin:
        begin = [begin[v.name] for v in p.variables]
    return race.run(p, o, deadline, **context, begin=begin)


def _continuous(p: Problem, o: Options, deadline: float, context) -> Result:
    large = sum(len(q.terms) for q in p.constraints) >= _GPU_NONZEROS
    if not p.quadratic and (o.engine == "cuopt" or o.engine == "auto" and large):
        r = cuopt.solve_lp(p, o, deadline) if cuopt.available() else None
        if r is not None:
            return r
    if o.engine in ("cpsat", "eiya"):
        return _integer(p, o, deadline, context)
    if p.quadratic and o.engine in _GENERAL:
        # The active set method of HiGHS is exact and fast, but sometimes it runs in circles.
        now = perf_counter()
        patience = min(0.3 * max(0.0, deadline - now), 0.5 + len(p.variables) / 100)
        r = highs.run(p, o, now + patience, **context)
        return r if r.status == "optimal" else _curved(p, o, deadline, context)
    return highs.run(p, o, deadline, **context)


def _dispatch(
    p: Problem, o: Options, deadline: float, context, *, split=True, begin=None
) -> Result:
    if o.engine == "cuopt" and not cuopt.available():
        raise ValueError("cuopt needs an NVIDIA GPU and the cuopt package")
    mip = any(v.kind != "continuous" for v in p.variables)
    curved = bool(p.definitions) or o.engine == "spatial"
    curved = curved or mip and bool(p.quadratic) and o.engine in _GENERAL
    stopped = None
    if not p.quadratic and not p.definitions:
        r, stopped = _special(p, o, deadline, context)
        if r is not None:
            return r
    elif o.engine in SPECIAL:
        raise ValueError(f"{o.engine} does not support quadratic objectives")
    if split and o.engine in ("auto", "portfolio") and (mip or curved):
        pieces = blocks.split(p)
        if pieces:

            def solve_part(*args):
                return _dispatch(*args, split=False)

            return parts.run(p, pieces, o, deadline, context, solve_part)
    if mip and p.quadratic and o.engine in ("auto", "portfolio", "selection"):
        pairs = selection.recognize(p)
        if pairs is not None:
            return selection.run(p, pairs, o, deadline, **context)
    if o.engine == "selection":
        raise ValueError(
            "This model does not have the structure that selection needs. Choose auto"
        )
    if curved:
        return _curved(p, o, deadline, context)
    if mip:
        r = _integer(p, o, deadline, context, stopped.start if stopped else begin)
    else:
        try:
            r = _continuous(p, o, deadline, context)
        except highs.Unsupported:
            if o.engine not in _GENERAL:
                raise
            return _curved(p, o, deadline, context)
    if stopped:
        r.details["fallback"] = str(stopped)
    return r


def _plain(p: Problem, values: dict, check):
    """Values without the noise of floating-point sums and tolerances, such as 20 for
    19.999999999999993 or 300 for 299.9999999, if they satisfy the model at least as well."""
    if p.quadratic or p.definitions or len(values) > 50_000:
        return values, check

    def attempt(clean):
        plain = {k: clean(x) + 0.0 if isinstance(x, float) else x for k, x in values.items()}
        return plain, check if plain == values else verify(p, plain)

    plain, again = attempt(_short)
    if again.valid and again.max_violation <= 1e-9 and again is not check:
        loss = check.objective - again.objective
        loss = loss if p.sense == "max" else -loss
        moved = max(abs(plain[k] - x) for k, x in values.items())
        # The objective may only get worse by what the noise had gained from breaking limits.
        if loss <= 0 or loss <= 1e-6 and moved <= 10 * check.max_violation:
            return plain, again
    plain, again = attempt(lambda x: round(x, 9))
    same = again.valid and again.max_violation <= max(check.max_violation, 1e-9)
    if same and math.isclose(again.objective, check.objective, rel_tol=1e-9, abs_tol=1e-9):
        return plain, again
    return values, check


def _short(x: float) -> float:
    """The number with at most three decimals that a solver meant, if there is one nearby."""
    near = (round(x, digits) for digits in range(4))
    return next((y for y in near if abs(x - y) <= 1e-6), round(x, 9))


def _checked(p: Problem, r: Result, exact: bool) -> Result:
    """Evaluate a solution on the original model. Nothing unverified leaves this function."""
    values = {v.name: r.values[v.name] for v in p.decisions}
    check = verify(p, values)
    curved = p.quadratic or p.definitions
    slack = 1e-6 * max(1.0, abs(r.objective or 0)) if curved else 1e-6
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
        return Result(
            status="error",
            engine=r.engine,
            message="The solution failed verification on the original model. Check the units of the coefficients",
            details={"violations": check.violations, "reported_objective": r.objective},
        )
    if not exact:
        values, check = _plain(p, values, check)
    update = {"objective": check.objective, "values": values}
    if r.status == "optimal" and not exact:
        update["bound"] = check.objective
    r = r.model_copy(update=update)
    r.details["max_violation"] = check.max_violation
    r.details["verified"] = True
    return r


def _run(p: Problem, o: Options, deadline: float, context, begin: dict | None) -> Result:
    """One goal: rewrite the model, choose a method and check the answer."""
    q = p
    structure = qubo.recognize(p) if o.engine in ("auto", "qubo") else None
    if o.engine == "semidefinite":
        s = signs.recognize(p)
        if s is None:
            raise ValueError(
                "semidefinite needs products of up to 400 binary variables. Limits have to be"
                " equations, conflicts or small budgets"
            )
        r = binary.prove(p, s, o, deadline, context)
    elif structure is not None and (
        qubo.available() or signs.recognize(p) and o.engine == "auto"
    ):
        r = binary.run(p, structure, o, deadline, context)
    elif o.engine == "qubo":
        if structure is not None:
            raise ValueError(f"qubo needs QQA. Install it with {qubo.INSTALL}")
        raise ValueError(
            "qubo needs a model with products of binary variables and no constraints"
        )
    else:
        if p.definitions and o.engine != "spatial":
            q = functions.linearize(p) or p
        q, _ = products.linearize(q)
        s = signs.recognize(p) if o.engine == "auto" and q is not p and begin is None else None
        if s is not None:
            small = o.model_copy(update={"threads": max(1, o.threads // 2)}) if o.threads else o

            def other(until, inner):
                return _dispatch(q, small, until, inner)

            r = binary.beside(p, s, o, deadline, context, other)
        else:
            r = _dispatch(q, o, deadline, context, begin=begin if q is p else None)
        if structure is not None and r.status != "optimal":
            r.details["hint"] = (
                f"QQA finds much better solutions for large models of this kind: {qubo.INSTALL}"
            )
    if r.status in ("optimal", "feasible"):
        r = _checked(p, r, exact=r.engine in SPECIAL and q is p)
    return _at_least(p, r, begin) if begin else r


def _at_least(p: Problem, r: Result, begin: dict) -> Result:
    """The plan someone already has, if the search found nothing better."""
    value = evaluate(p, begin)
    if r.values and (r.objective >= value if p.sense == "max" else r.objective <= value):
        return r
    known = r.status in ("optimal", "feasible", "limit") and r.bound is not None
    bound = r.bound if known else None
    if r.status == "optimal":
        bound = max(bound, value) if p.sense == "max" else min(bound, value)
    gap = abs(value - bound) / max(1e-10, abs(value)) if known else None
    return Result(
        status="optimal" if known and gap <= 1e-9 else "feasible",
        engine=r.engine,
        objective=value,
        values=begin,
        bound=bound,
        gap=gap,
        message="No plan better than the one given was found",
        details=r.details | {"from_start": True, "verified": True},
    )


def _known(p: Problem, values: Mapping) -> dict:
    """A plan to start from, checked like any other."""
    missing = [v.name for v in p.decisions if v.name not in values]
    if missing:
        raise ValueError(f"The plan to start from has no value for {', '.join(missing[:4])}")
    plan = {v.name: values[v.name] for v in p.decisions}
    check = verify(p, plan)
    if not check.valid:
        raise ValueError(f"The plan to start from breaks a limit: {check.violations[0]}")
    return plan


def solve(
    model: Problem | dict,
    *,
    start: Mapping | None = None,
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

    start is a plan that you already have. The answer is never worse than that.
    on_progress receives a dictionary for each better solution or bound. on_view receives what
    a picture of the search needs: nodes of a branch and cut tree if eiyaopt[scip] is
    installed, and the relaxed variables of QQA on quadratic binary models. Setting the
    threading.Event passed as cancel stops the search and returns the best solution so far.
    """
    began = perf_counter()
    o = Options(
        engine=engine,
        time_limit=time_limit,
        relative_gap=relative_gap,
        seed=seed,
        threads=threads,
    )
    p = Problem.model_validate(model)
    context = {"start": began, "cancel": cancel, "emit": on_progress, "on_view": on_view}
    deadline = began + o.time_limit
    begin = None if start is None else _known(p, start)
    if p.goals:

        def one(q: Problem, seconds: float, plan) -> Result:
            # Progress of a later goal would look like a jump of the first one.
            inner = context if plan is None else context | {"emit": None, "on_view": None}
            q = Problem.model_validate(q)
            return _run(q, o, perf_counter() + seconds, inner, begin if plan is None else plan)

        r = goals.run(p, deadline, one)
    else:
        r = _run(p, o, deadline, context, begin)
    return r.model_copy(update={"elapsed": perf_counter() - began})


__all__ = ["recognize", "solve"]
