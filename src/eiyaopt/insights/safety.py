"""Does a plan survive if the numbers are a little wrong, and what would make it safe?

Demands, durations and yields are estimates. `stress` tries a plan on many random versions of
the model. `protect` looks for the best plan that keeps its promises with a given probability.
It adds the reserve of Bertsimas and Sim (2004), which stays linear and holds for any
independent, symmetric deviation within the spread, so it is on the careful side.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np

from ..definitions import complete
from ..engines.goals import fresh
from ..schema import Constraint, Problem, Result, Variable
from ..solver import solve
from ..verify import dot, evaluate

LEVELS = (0.0, 0.5, 0.8, 0.9, 0.95, 0.99, 1.0)
Spread = float | Mapping[str, float]


def _estimates(row: Constraint, spread: Spread) -> tuple[dict[str, float], float]:
    """How far each number of a limit may be off: coefficients, and the limit itself.

    Ones that only count or connect things are exact, and so is a limit of 0 or 1 on them.
    """
    if row.op == "==":
        return {}, 0.0  # no reserve can protect an equation
    if isinstance(spread, Mapping):
        share = spread.get(row.name, 0.0)
        counting = False
    else:
        share, counting = spread, all(abs(c) == 1 for c in row.terms.values())
    if not share:
        return {}, 0.0
    terms = {k: share * abs(c) for k, c in row.terms.items() if c and abs(c) != 1}
    exact = counting and row.rhs in (-1, 0, 1)
    return terms, 0.0 if exact else share * abs(row.rhs)


def _check(spread: Spread):
    shares = spread.values() if isinstance(spread, Mapping) else [spread]
    if not all(0 <= x <= 1 for x in shares):
        raise ValueError("A spread is a share between 0 and 1, such as 0.1 for ten percent")


def stress(
    p: Problem, values: Mapping[str, float], *, spread: Spread = 0.05, trials: int = 2000,
    seed: int = 0,
) -> dict[str, Any]:  # fmt: skip
    """The share of random versions of the model in which a plan still meets every limit.

    Every uncertain number moves on its own, evenly between -spread and +spread. A mapping
    gives each limit its own spread, and leaves the others exact.
    """
    _check(spread)
    if not 1 <= trials <= 100_000:
        raise ValueError("trials must be between 1 and 100,000")
    values = complete(p, values)
    rng = np.random.default_rng(seed)
    good = np.ones(trials, dtype=bool)
    limits, exact = [], 0
    for row in p.constraints:
        terms, own = _estimates(row, spread)
        sizes = np.array([d * abs(values[k]) for k, d in terms.items()] + [own])
        sizes = sizes[sizes > 0]
        if not sizes.size:
            exact += 1
            continue
        lhs = dot(row.terms, values)
        room = row.rhs - lhs if row.op == "<=" else lhs - row.rhs
        moved = _errors(rng, sizes, trials)
        broken = moved > room + 1e-9 * max(1.0, abs(row.rhs))
        good &= ~broken
        if broken.any():
            short = float((moved[broken] - room).mean())
            limits.append({"name": row.name, "fails": float(broken.mean()), "short": short})
    return {
        "safe": float(good.mean()),
        "limits": sorted(limits, key=lambda q: -q["fails"]),
        "trials": trials,
        "exact": exact,
    }


def _errors(rng, sizes: np.ndarray, trials: int) -> np.ndarray:
    """The sum of independent errors for each trial, in blocks that fit into memory."""
    total = np.zeros(trials)
    width = max(1, 4_000_000 // trials)
    for start in range(0, sizes.size, width):
        block = sizes[start : start + width]
        total += rng.uniform(-1, 1, (trials, block.size)) @ block
    return total


def _reserve(count: int, sure: float) -> float:
    """How many numbers may be fully off at once before a limit breaks with less certainty.

    The bound on the probability is the one of Theorem 3 in Bertsimas and Sim (2004).
    """
    if sure >= 1:
        return float(count)
    if sure <= 0:
        return 0.0
    if count > 1000:  # the simpler bound of their Theorem 2 is close enough
        return min(float(count), math.sqrt(-2 * count * math.log(1 - sure)))
    from scipy.special import comb, gammaln

    def failing(budget: float) -> float:
        middle = (budget + count) / 2
        whole = math.floor(middle)
        at = np.arange(whole + 1, count + 1)
        logs = gammaln(count + 1) - gammaln(at + 1) - gammaln(count - at + 1)
        tail = float(np.exp(logs - count * math.log(2)).sum())
        here = float(comb(count, whole)) / 2.0**count if whole <= count else 0.0
        return (1 - (middle - whole)) * here + tail

    if failing(count) > 1 - sure:
        return float(count)
    low, high = 0.0, float(count)
    for _ in range(50):
        middle = (low + high) / 2
        low, high = (middle, high) if failing(middle) > 1 - sure else (low, middle)
    return high


def fortify(p: Problem, *, spread: Spread = 0.05, sure: float = 0.95) -> Problem:
    """The model with a reserve in every limit whose numbers are estimates."""
    _check(spread)
    if not 0 <= sure <= 1:
        raise ValueError("sure must be between 0 and 1, such as 0.95")
    used = {v.name for v in p.variables} | {r.name for r in p.constraints}
    limits = {v.name: v for v in p.variables}
    variables, rows = list(p.variables), []
    sizes: dict[str, str] = {}

    def name(label: str) -> str:
        label = fresh(label, used)
        used.add(label)
        return label

    def size(k: str) -> tuple[str, float]:
        """A variable and a factor whose product is the absolute value of a decision."""
        v = limits[k]
        if v.lb is not None and v.lb >= 0:
            return k, 1.0
        if v.ub is not None and v.ub <= 0:
            return k, -1.0
        if k not in sizes:
            sizes[k] = name(f"size of {k}")
            variables.append(Variable(name=sizes[k]))
            for sign in (1.0, -1.0):
                terms = {k: sign, sizes[k]: -1.0}
                rows.append(Constraint(name=name(f"size of {k}"), terms=terms, op="<=", rhs=0))
        return sizes[k], 1.0

    for row in p.constraints:
        terms, own = _estimates(row, spread)
        count = len(terms) + bool(own)
        budget = _reserve(count, sure)
        if not budget:
            rows.append(row)
            continue
        sign = 1.0 if row.op == "<=" else -1.0
        held = dict(row.terms)
        if budget >= count:  # everything may be off at once
            for k, d in terms.items():
                other, factor = size(k)
                held[other] = held.get(other, 0.0) + sign * d * factor
            held = {k: c for k, c in held.items() if c}
            update = {"terms": held, "rhs": row.rhs - sign * own}
            rows.append(row.model_copy(update=update))
            continue
        base = name(f"reserve of {row.name}")
        variables.append(Variable(name=base))
        held[base] = sign * budget
        for k, d in [*terms.items(), *([(None, own)] if own else [])]:
            extra = name(f"reserve of {row.name}: {k or 'limit'}")
            variables.append(Variable(name=extra))
            held[extra] = sign
            need, rhs = {base: 1.0, extra: 1.0}, 0.0
            if k is None:
                rhs = d
            else:
                other, factor = size(k)
                need[other] = -d * factor
            rows.append(Constraint(name=name(extra), terms=need, op=">=", rhs=rhs))
        rows.append(row.model_copy(update={"terms": held}))
    return p.model_copy(update={"variables": variables, "constraints": rows})


def protect(
    p: Problem, *, spread: Spread = 0.05, sure: float = 0.95, time_limit: float = 20, **options
) -> Result:
    """The best plan in which every single limit holds with probability `sure` or more.

    details["safety"] has the measured share of random versions in which all limits hold at once.
    """
    q = fortify(p, spread=spread, sure=sure)
    r = solve(q, time_limit=time_limit, **options)
    if not r.values:
        return r
    values = {v.name: r.values[v.name] for v in p.decisions}
    safety = stress(p, values, spread=spread) | {"sure": sure}
    update = {"values": values, "objective": evaluate(p, values)}
    return r.model_copy(update=update | {"details": r.details | {"safety": safety}})


def price_of_safety(
    p: Problem, *, spread: Spread = 0.05, levels=LEVELS, time_limit: float = 20, **options
) -> list[dict[str, Any]]:
    """The best value for each level of certainty, from none to complete."""
    out = []
    for sure in levels:
        r = protect(p, spread=spread, sure=sure, time_limit=time_limit / len(levels), **options)
        out.append(
            {
                "sure": sure,
                "status": r.status,
                "value": r.objective,
                "values": r.values,
                "safe": r.details["safety"]["safe"] if r.values else None,
                "limits": r.details["safety"]["limits"][:5] if r.values else [],
            }
        )
    return out
