"""Identical machines: spread jobs so that the busiest machine finishes as early as possible.

    minimize  C   subject to  sum_j x_ij = 1,   sum_i p_i x_ij <= C

The machines are interchangeable and the relaxation balances them perfectly by splitting jobs,
so branch and bound finds good plans and then cannot prove anything. Asking whether C is enough
is a packing question, and column generation answers that well.
"""

from __future__ import annotations

import math
import random
from collections import Counter
from dataclasses import dataclass
from time import perf_counter

from ...matrix import common_step
from ...schema import Problem, Result
from ...verify import dot
from ..solvers import cpsat
from . import packing

_MAX_LOAD = 200_000
_MAX_PATTERNS = 60_000


@dataclass(frozen=True)
class _Jobs:
    jobs: list[dict[int, str]]  # job -> {machine: variable}
    lengths: list[int]
    machines: int
    end: str
    floor: int  # lower limit of C in units
    unit: float


def recognize(p: Problem) -> _Jobs | None:
    """One end variable, equal lengths on every machine, and nothing else."""
    goal = [k for k, c in p.objective.items() if c]
    if p.sense != "min" or len(goal) != 1 or p.objective[goal[0]] <= 0:
        return None
    end = goal[0]
    kinds = {v.name: v for v in p.variables}
    if kinds[end].ub is not None or kinds[end].kind == "binary":
        return None
    if any(
        v.kind == "continuous" or (v.lb, v.ub) != (0, 1) for v in p.variables if v.name != end
    ):
        return None
    loads, picks = [], []
    for r in p.constraints:
        sign = -1 if r.op == ">=" else 1
        terms = {k: sign * c for k, c in r.terms.items() if c}
        if end in terms:
            scale = -terms.pop(end)
            if r.op == "==" or r.rhs or scale <= 0 or not terms or min(terms.values()) <= 0:
                return None
            loads.append({k: c / scale for k, c in terms.items()})
        elif r.op != "<=" and r.rhs == 1 and all(c == sign for c in terms.values()):
            picks.append(list(terms))
        else:
            return None
    if len(loads) < 2 or len(picks) < 2:
        return None
    home = {k: (j, c) for j, load in enumerate(loads) for k, c in load.items()}
    if len(home) != len(p.variables) - 1 or sum(map(len, loads)) != len(home):
        return None
    jobs, lengths = [], []
    for group in picks:
        if len(group) != len(loads) or any(k not in home for k in group):
            return None
        if (
            len({home[k][0] for k in group}) != len(loads)
            or len({home[k][1] for k in group}) != 1
        ):
            return None
        jobs.append({home[k][0]: k for k in group})
        lengths.append(home[group[0]][1])
    if sum(map(len, picks)) != len(home) or len({k for g in picks for k in g}) != len(home):
        return None
    step = common_step(lengths)
    if step is None or sum(lengths) / float(step) / len(loads) > _MAX_LOAD:
        return None
    unit = float(step)
    if kinds[end].kind == "integer" and not unit.is_integer():
        return None
    floor = 0 if kinds[end].lb is None else math.ceil(kinds[end].lb / unit - 1e-9)
    if floor * unit > (kinds[end].lb or 0) + 1e-9 and floor > 0:
        return None  # a lower limit between two possible loads
    return _Jobs(jobs, [round(c / unit) for c in lengths], len(loads), end, floor, unit)


def _bound(lengths, machines) -> int:
    """Average load, the longest job, and pigeonhole bounds on the k m + 1 longest jobs."""
    ordered = sorted(lengths, reverse=True)
    best = max(ordered[0], -(-sum(ordered) // machines))
    for k in range(1, (len(ordered) - 1) // machines + 1):
        top = ordered[: k * machines + 1]
        best = max(best, sum(top[-(k + 1) :]))
    return best


def _balance(lengths, machines, target, deadline):
    """Longest job first, then split pairs of machines as evenly as possible."""
    groups: list[list[int]] = [[] for _ in range(machines)]
    load = [0] * machines
    for i in sorted(range(len(lengths)), key=lambda i: -lengths[i]):
        j = min(range(machines), key=load.__getitem__)
        groups[j].append(i)
        load[j] += lengths[i]
    while max(load) > target and perf_counter() < deadline:
        worst = max(range(machines), key=load.__getitem__)
        for j in sorted(range(machines), key=load.__getitem__):
            if j == worst:
                continue
            first = _half(lengths, groups[worst] + groups[j])
            total = sum(lengths[i] for i in first)
            both = load[worst] + load[j]
            if max(total, both - total) < load[worst]:
                chosen = set(first)
                groups[worst], groups[j] = (
                    first,
                    [i for i in groups[worst] + groups[j] if i not in chosen],
                )
                load[worst], load[j] = total, both - total
                break
            if perf_counter() >= deadline:
                break
        else:
            break
    return groups


def _shuffle(lengths, groups, target, deadline):
    """Re-split random pairs with a machine that is over the target until none is."""
    rng = random.Random(0)
    load = [sum(lengths[i] for i in g) for g in groups]
    over = [j for j, x in enumerate(load) if x > target]
    for _ in range(400 * len(lengths)):
        if not over or perf_counter() >= deadline:
            break
        a = rng.choice(over)
        b = rng.randrange(len(groups))
        if a == b:
            continue
        members = groups[a] + groups[b]
        rng.shuffle(members)
        first = _half(lengths, members)
        chosen = set(first)
        groups[a], groups[b] = first, [i for i in members if i not in chosen]
        load[a] = sum(lengths[i] for i in first)
        load[b] = sum(lengths[i] for i in groups[b])
        over = [j for j, x in enumerate(load) if x > target]
    return not over


def _half(lengths, members) -> list[int]:
    """The subset whose total comes closest to half, by dynamic programming on bits."""
    reach = [1]
    for i in members:
        reach.append(reach[-1] | reach[-1] << lengths[i])
    half = sum(lengths[i] for i in members) // 2
    total = (reach[-1] & ((1 << half + 1) - 1)).bit_length() - 1
    out = []
    for at in range(len(members) - 1, -1, -1):
        if not reach[at] >> total & 1:
            out.append(members[at])
            total -= lengths[members[at]]
    return out


def run(p: Problem, data: _Jobs, deadline: float) -> Result:
    lengths, m = data.lengths, data.machines
    lower = max(_bound(lengths, m), data.floor)
    groups = _balance(lengths, m, lower, perf_counter() + 0.3 * (deadline - perf_counter()))
    upper = max(data.floor, *(sum(lengths[i] for i in g) for g in groups))
    sizes = sorted(set(lengths), reverse=True)
    counts = [lengths.count(w) for w in sizes]
    probes = 0
    while lower < upper and perf_counter() < deadline:
        now = perf_counter()
        trial = [list(g) for g in groups]
        if _shuffle(lengths, trial, lower, now + min(2.0, 0.2 * (deadline - now))):
            groups, upper = trial, lower
            break
        # Loads just above the bound are the hard ones, and usually the answer.
        now = perf_counter()
        plan, bins, _ = packing.pack(sizes, counts, lower, now + (deadline - now) / 2, m)
        probes += 1
        if len(plan) <= m:
            groups, upper = _hand_out(lengths, plan, sizes, m), lower
        elif bins > m:
            lower += 1
        else:
            plan = _exact(sizes, counts, lower, m, deadline)
            if plan is None:
                break
            if plan:
                groups, upper = _hand_out(lengths, plan, sizes, m), lower
            else:
                lower += 1
    values = {k: 0 for places in data.jobs for k in places.values()}
    for j, group in enumerate(groups):
        for i in group:
            values[data.jobs[i][j]] = 1
    end = max(data.floor, *(sum(lengths[i] for i in g) for g in groups))
    values[data.end] = end * data.unit
    if float(values[data.end]).is_integer():
        values[data.end] = int(values[data.end])
    done = lower >= end
    # The same arithmetic as the final check, so that both agree to the last digit.
    objective = dot(p.objective, values, p.offset)
    bound = dot(p.objective, values | {data.end: lower * data.unit}, p.offset)
    return Result(
        status="optimal" if done else "feasible",
        engine="makespan",
        values={v.name: values[v.name] for v in p.variables},
        objective=objective,
        bound=objective if done else bound,
        gap=0.0 if done else (objective - bound) / max(1e-10, abs(objective)),
        message="Found the most even split of the work"
        if done
        else "Found a feasible solution. Optimality is not proven",
        details={"method": "packing-search", "machines": m, "jobs": len(lengths),
                 "probes": probes},
    )  # fmt: skip


def _exact(sizes, counts, capacity, machines, deadline):
    """List every load that wastes no more than there is to spare and pick a set of them.

    Returns the loads, an empty list if the machines are not enough, or None if undecided.
    """
    if not cpsat.HAS_CPSAT:
        return None
    spare = machines * capacity - sum(w * c for w, c in zip(sizes, counts, strict=True))
    if spare < 0:
        return []
    patterns: list[dict[int, int]] = []
    smallest = [min(sizes[i:]) for i in range(len(sizes))]

    def extend(i, room, chosen):
        if len(patterns) > _MAX_PATTERNS or perf_counter() >= deadline:
            return
        if room <= spare:
            patterns.append(dict(chosen))
        for s in range(i, len(sizes)):
            if smallest[s] > room:
                return
            for take in range(min(counts[s], room // sizes[s]), 0, -1):
                chosen[s] = take
                extend(s + 1, room - take * sizes[s], chosen)
                del chosen[s]

    extend(0, capacity, {})
    if len(patterns) > _MAX_PATTERNS or perf_counter() >= deadline:
        return None
    cp_model = cpsat.cp_model
    model = cp_model.CpModel()
    times = [
        model.new_int_var(0, min(machines, *(counts[s] // k for s, k in q.items())), "")
        if q
        else model.new_int_var(0, machines, "")
        for q in patterns
    ]
    model.add(sum(times) == machines)
    rows: list[list] = [[] for _ in sizes]
    for q, t in zip(patterns, times, strict=True):
        for s, k in q.items():
            rows[s].append(k * t)
    for row, count in zip(rows, counts, strict=True):
        model.add(sum(row) == count)
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = max(0.05, deadline - perf_counter())
    status = solver.solve(model)
    if status == cp_model.INFEASIBLE:
        return []
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return None
    return [q for q, t in zip(patterns, times, strict=True) for _ in range(solver.value(t)) if q]


def _hand_out(lengths, plan, sizes, machines):
    waiting = {w: [i for i, length in enumerate(lengths) if length == w] for w in sizes}
    groups = [
        [waiting[sizes[s]].pop() for s, count in Counter(pattern).items() for _ in range(count)]
        for pattern in plan
    ]
    return groups + [[] for _ in range(machines - len(groups))]
