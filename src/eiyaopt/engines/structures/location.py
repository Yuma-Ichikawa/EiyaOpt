"""Open sites and serve everybody from the cheapest open one.

    min sum f_j y_j + sum c_ij x_ij,  sum_j x_ij = 1,  x_ij <= y_j  (or sum_i x_ij <= M y_j)

and possibly limits on the number of open sites. Prices v_i for serving each customer give the
Lagrangian bound sum v_i + sum_j min(0, f_j - sum_i max(0, v_i - c_ij)). Subgradient steps bring
it close to the best relaxation in well under a second, while local search opens, closes and
exchanges sites. Then most sites are ruled out by their reduced costs, and a small model with
strong rows remains for the general solvers.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from time import perf_counter

import numpy as np

from ...schema import Constraint, Problem, Result, Variable
from ...verify import evaluate
from .knapsack import Unsupported

_SMALL = 1500  # pairs below which the general solvers are quick enough
_LARGE = 20_000_000


@dataclass(frozen=True)
class Location:
    sites: list[str]
    open_cost: np.ndarray
    cost: np.ndarray  # customers x sites, `far` where a pair does not exist
    far: float  # more than any plan costs
    names: dict[tuple[int, int], str]
    least: int
    most: int


def recognize(p: Problem) -> Location | None:
    if p.quadratic or p.definitions or len(p.variables) < _SMALL or len(p.variables) > _LARGE:
        return None
    kinds = {v.name: v for v in p.variables}
    sign = 1.0 if p.sense == "min" else -1.0
    customer: dict[str, int] = {}
    link: dict[str, str] = {}
    counts, groups, exact = [], [], True
    for r in p.constraints:
        terms = {k: c for k, c in r.terms.items() if c}
        if r.rhs == 0 and r.op in ("<=", ">=") and len(terms) >= 2:
            s = 1.0 if r.op == "<=" else -1.0
            negative = [k for k, c in terms.items() if s * c < 0]
            if len(negative) != 1:
                return None
            y = negative[0]
            inside = [(k, s * c) for k, c in terms.items() if k != y]
            if (
                kinds[y].kind != "binary"
                or -s * terms[y] < math.fsum(c for _, c in inside) - 1e-9
            ):
                return None  # a capacity, which needs other methods
            for k, _ in inside:
                if link.setdefault(k, y) != y:
                    return None
        elif all(c == 1 for c in terms.values()):
            groups.append((r, terms))
        else:
            return None
    sites = list(dict.fromkeys(link.values()))
    at = {y: j for j, y in enumerate(sites)}
    least, most = 0, len(sites)
    number = 0
    for r, terms in groups:
        if terms.keys() <= at.keys():
            if len(terms) != len(sites) or r.rhs != int(r.rhs):
                return None
            counts.append(r)
            if r.op != "<=":
                least = max(least, int(r.rhs))
            if r.op != ">=":
                most = min(most, int(r.rhs))
            continue
        if r.rhs != 1 or r.op == "<=" or not terms.keys() <= link.keys():
            return None
        exact &= r.op == "=="
        for k in terms:
            if customer.setdefault(k, number) != number:
                return None
        number += 1
    if customer.keys() != link.keys() or len(link) + len(sites) != len(kinds) or least > most:
        return None
    cost = np.full((number, len(sites)), np.inf)
    names = {}
    for k, i in customer.items():
        j, v = at[link[k]], kinds[k]
        c = sign * p.objective.get(k, 0.0)
        full = v.lb == 0 and (v.ub is None or v.ub >= 1) and v.kind != "integer"
        if not full or (i, j) in names or (c < 0 and not exact):
            return None
        names[i, j] = k
        cost[i, j] = c
    if any((kinds[y].lb, kinds[y].ub) != (0, 1) for y in sites):
        return None
    open_cost = np.array([sign * p.objective.get(y, 0.0) for y in sites])
    known = np.where(np.isfinite(cost), np.abs(cost), 0.0)
    far = 2.0 * float(known.max(axis=1, initial=0.0).sum() + np.abs(open_cost).sum()) + 1.0
    cost[~np.isfinite(cost)] = far
    return Location(sites, open_cost, cost, far, names, least, most)


class _Local:
    """Open, close and exchange sites as long as that helps."""

    def __init__(self, data: Location, deadline: float):
        self.d, self.deadline = data, deadline

    def value(self, chosen: np.ndarray) -> float:
        if not chosen.any():
            return math.inf
        return float(self.d.open_cost[chosen].sum() + self.d.cost[:, chosen].min(axis=1).sum())

    def improve(self, chosen: np.ndarray) -> tuple[np.ndarray, float]:
        d, chosen = self.d, chosen.copy()
        value = self.value(chosen)
        while perf_counter() < self.deadline:
            places = np.flatnonzero(chosen)
            ranked = d.cost[:, places]
            first = np.argmin(ranked, axis=1)
            rows = np.arange(len(ranked))
            near = ranked[rows, first]
            if len(places) > 1:
                ranked = ranked.copy()
                ranked[rows, first] = np.inf
                second = ranked.min(axis=1)
            else:
                second = np.full(len(near), 2 * d.far)
            # Opening j gains what customers save. Closing r costs the way to the second site.
            saving = np.maximum(0.0, near[:, None] - d.cost)
            gain = saving.sum(axis=0) - d.open_cost
            gain[places] = -np.inf
            loss = np.bincount(first, second - near, len(places)) - d.open_cost[places]
            # For an exchange, customers of r may go to j instead of their second site.
            capped = np.minimum(second[:, None], np.maximum(d.cost, near[:, None]))
            extra = second[:, None] - capped
            both = np.zeros((len(places), d.cost.shape[1]))
            np.add.at(both, first, extra)
            swap = gain[None, :] - loss[:, None] + both
            moves = []
            if len(places) < d.most:
                j = int(np.argmax(gain))
                moves.append((gain[j], None, j))
            if len(places) > max(1, d.least):
                r = int(np.argmin(loss))
                moves.append((-loss[r], r, None))
            r, j = np.unravel_index(int(np.argmax(swap)), swap.shape)
            moves.append((swap[r, j], int(r), int(j)))
            best, r, j = max(moves, key=lambda q: q[0])
            if not best > 1e-9 * max(1.0, abs(value)):
                break
            if r is not None:
                chosen[places[r]] = False
            if j is not None:
                chosen[j] = True
            now = self.value(chosen)
            if not now < value:
                break
            value = now
        return chosen, value


def _pick(reduced: np.ndarray, least: int, most: int) -> np.ndarray:
    """The sites that the relaxation opens for given prices."""
    chosen = reduced < 0
    count = int(chosen.sum())
    if least <= count <= most:
        return chosen
    order = np.argsort(reduced, kind="stable")
    chosen = np.zeros(len(reduced), bool)
    chosen[order[: most if count > most else least]] = True
    return chosen


def _bound(d: Location, local: _Local, start, value, deadline):
    """Subgradient steps. Returns the bound, the prices, and the best sites on the way."""
    ordered = np.sort(d.cost, axis=1)
    prices = ordered[:, min(1, ordered.shape[1] - 1)].copy()
    prices = np.where(prices >= d.far, ordered[:, 0], prices)
    best_prices, top, chosen = prices.copy(), -math.inf, start
    step, still = 1.5, 0
    for turn in range(3000):
        room = np.maximum(0.0, prices[:, None] - d.cost)
        reduced = d.open_cost - room.sum(axis=0)
        open_ = _pick(reduced, d.least, d.most)
        low = float(prices.sum() + reduced[open_].sum())
        if low > top + 1e-7 * abs(top):
            still = 0
        else:
            still += 1
        if low > top:
            top, best_prices = low, prices.copy()
        if value - top <= 1e-9 * max(1.0, abs(value)) or perf_counter() > deadline:
            break
        if turn % 40 == 20 and open_.any():
            there, found = local.improve(open_)
            if found < value:
                chosen, value = there, found
        if still >= 25:
            step, still = step / 2, 0
            prices = best_prices.copy()
            if step < 1e-4:
                break
            continue
        slope = 1.0 - (room[:, open_] > 0).sum(axis=1)
        size = float(slope @ slope)
        if size == 0:
            break
        prices = prices + step * max(value - low, 1e-9 * abs(value)) / size * slope
    return top, best_prices, chosen, value


def _reduced(d: Location, prices, low, value, chosen) -> tuple[np.ndarray, np.ndarray]:
    """Sites that may be open in a better plan, and pairs that it may use."""
    gap = (value - low) * (1 + 1e-9) + 1e-9 * max(1.0, abs(value))
    room = np.maximum(0.0, prices[:, None] - d.cost)
    reduced = d.open_cost - room.sum(axis=0)
    open_ = _pick(reduced, d.least, d.most)
    # Opening one more site costs its reduced cost. An exchange saves that of another one, and
    # is the only way if no more sites are allowed.
    worst = float(reduced[open_].max()) if open_.any() else 0.0
    relief = -worst if open_.sum() == d.most else min(0.0, -worst)
    possible = open_ | (reduced + relief <= gap)
    possible |= chosen
    pairs = (d.cost - prices[:, None] <= gap) & possible & (d.cost < d.far)
    return possible, pairs


def run(p: Problem, d: Location, deadline: float, *, solve_rest, emit=None) -> Result:
    began = perf_counter()
    sign = 1.0 if p.sense == "min" else -1.0
    local = _Local(d, began + 0.3 * (deadline - began))
    if d.most < 1 or (d.cost.min(axis=1) >= d.far).any():
        return Result(
            status="infeasible", engine="location", message="No feasible solution exists"
        )
    # Greedy start: the best single site, and as many more as the model demands.
    chosen = np.zeros(len(d.sites), bool)
    totals = d.cost.sum(axis=0) + d.open_cost
    chosen[int(np.argmin(totals))] = True
    while chosen.sum() < d.least:
        near = d.cost[:, chosen].min(axis=1)
        gain = np.maximum(0.0, near[:, None] - d.cost).sum(axis=0) - d.open_cost
        gain[chosen] = -np.inf
        chosen[int(np.argmax(gain))] = True
    chosen, value = local.improve(chosen)
    half = began + 0.4 * (deadline - began)
    low, prices, chosen, value = _bound(d, local, chosen, value, half)
    chosen, value = local.improve(chosen)
    if value >= d.far:
        raise Unsupported("location found no plan that serves everybody")

    def plan(chosen) -> dict[str, int | float]:
        places = np.flatnonzero(chosen)
        nearest = places[np.argmin(d.cost[:, places], axis=1)]
        values = {v.name: 0 for v in p.variables}
        values |= {d.sites[j]: 1 for j in places}
        values |= {d.names[i, int(j)]: 1 for i, j in enumerate(nearest)}
        return values

    def tell(source):
        if emit:
            a, b = sign * value + p.offset, sign * low + p.offset
            emit({"t": round(perf_counter() - began, 3), "objective": a, "bound": b,
                  "gap": abs(a - b) / max(1e-10, abs(a)), "source": source})  # fmt: skip

    tell("location")
    possible, pairs = _reduced(d, prices, low, value, chosen)
    details = {"method": "prices", "sites": int(possible.sum()), "pairs": int(pairs.sum())}
    done = value - low <= 1e-9 * max(1.0, abs(value))
    status = "optimal" if done else "feasible"
    bound = value if done else low
    if not done:

        def follow(point):
            if emit and point["objective"] is not None:
                a = sign * min(value, point["objective"]) + p.offset
                b = sign * max(low, point["bound"] or low) + p.offset
                emit(point | {"objective": a, "bound": b, "gap": abs(a - b) / max(1e-10, abs(a))})

        rest = _rest(d, possible, pairs)
        r = solve_rest(rest, _inside(d, chosen, pairs), deadline, follow)
        details["rest"] = r.engine
        if r.values:
            found = np.array([r.values.get(y, 0) > 0.5 for y in d.sites])
            now = local.value(found)
            if now < value:
                chosen, value = found, now
        if r.status == "optimal":
            status, bound = "optimal", value
        elif r.status == "infeasible":
            status, bound = "optimal", value  # nothing better is left
        elif r.bound is not None:
            bound = max(low, min(value, r.bound))
    values = plan(chosen)
    objective = evaluate(p, values)
    limit = objective if status == "optimal" else sign * bound + p.offset
    return Result(
        status=status, engine="location", values=values, objective=objective, bound=limit,
        gap=abs(objective - limit) / max(1e-10, abs(objective)), details=details,
        message="Found the optimal solution" if status == "optimal"
        else "Found a feasible solution. Optimality is not proven",
    )  # fmt: skip


def _inside(d: Location, chosen, pairs) -> dict[str, float] | None:
    """The best plan in the variables of the small model, if it can be stated there."""
    places = np.flatnonzero(chosen)
    values = {d.sites[j]: 0.0 for j in np.flatnonzero(pairs.any(axis=0) | chosen)}
    values |= {
        d.names[i, j]: 0.0
        for i, j in zip(*map(np.ndarray.tolist, np.nonzero(pairs)), strict=True)
    }
    for j in places:
        values[d.sites[j]] = 1.0
    for i, j in enumerate(places[np.argmin(d.cost[:, places], axis=1)].tolist()):
        if not pairs[i, j]:
            return None
        values[d.names[i, j]] = 1.0
    return values


def _rest(d: Location, possible, pairs) -> Problem:
    """What is left, with one strong row per pair."""
    used = np.flatnonzero(pairs.any(axis=0) | possible)
    variables = [Variable(name=d.sites[j], kind="binary") for j in used]
    objective = {d.sites[j]: float(d.open_cost[j]) for j in used if d.open_cost[j]}
    rows = []
    for i in range(len(d.cost)):
        mine = {}
        for j in np.flatnonzero(pairs[i]).tolist():
            k = d.names[i, j]
            variables.append(Variable(name=k))
            if d.cost[i, j]:
                objective[k] = float(d.cost[i, j])
            mine[k] = 1.0
            rows.append(
                Constraint(name=f"{k} open", terms={k: 1.0, d.sites[j]: -1.0}, op="<=", rhs=0)
            )
        rows.append(Constraint(name=f"serve {i}", terms=mine, op="==", rhs=1))
    count = {d.sites[j]: 1.0 for j in used}
    if d.least > 0:
        rows.append(Constraint(name="at least", terms=count, op=">=", rhs=d.least))
    if d.most < len(d.sites):
        rows.append(Constraint(name="at most", terms=count, op="<=", rhs=d.most))
    return Problem(
        name="sites", sense="min", variables=variables, constraints=rows, objective=objective
    )
