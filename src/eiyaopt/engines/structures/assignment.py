"""Recognize unordered bipartite assignment equalities, including missing arcs."""

from time import perf_counter

from ...schema import Problem, Result
from ...verify import dot


def recognize(p: Problem):
    rows = p.constraints
    if len(rows) < 2 or len(rows) % 2 or len(rows) > 4096:
        return None
    if any(r.op != "==" or r.rhs != 1 for r in rows):
        return None
    if any(v.kind != "binary" or v.lb != 0 or v.ub != 1 for v in p.variables):
        return None
    if any(not c.is_integer() or abs(c) * len(rows) > 2**48 for c in p.objective.values()):
        return None
    incidence = {v.name: [] for v in p.variables}
    adj = [[] for _ in rows]
    for i, r in enumerate(rows):
        for k, c in r.terms.items():
            if not c:
                continue
            if c != 1 or len(incidence[k]) == 2:
                return None
            incidence[k].append(i)
    for ends in incidence.values():
        if len(ends) != 2:
            return None
        i, j = ends
        adj[i].append(j)
        adj[j].append(i)
    color = [-1] * len(rows)
    for root in range(len(rows)):
        if color[root] != -1:
            continue
        color[root] = 0
        todo = [root]
        while todo:
            i = todo.pop()
            for j in adj[i]:
                if color[j] == color[i]:
                    return None
                if color[j] == -1:
                    color[j] = 1 - color[i]
                    todo.append(j)
    return color, incidence


def run(p, structure, deadline):
    import numpy as np
    from scipy.optimize import linear_sum_assignment

    color, incidence = structure
    left = {i: n for n, i in enumerate(i for i, c in enumerate(color) if c == 0)}
    right = {i: n for n, i in enumerate(i for i, c in enumerate(color) if c == 1)}
    infeasible = Result(
        status="infeasible", engine="assignment", message="No complete assignment exists"
    )
    if len(left) != len(right):
        return infeasible
    costs = np.full((len(left), len(right)), np.inf)
    keys = {}
    for k, (i, j) in incidence.items():
        if color[i]:
            i, j = j, i
        ij = left[i], right[j]
        cost = p.objective.get(k, 0) * (1 if p.sense == "min" else -1)
        if cost < costs[ij]:
            costs[ij] = cost
            keys[ij] = k
    if perf_counter() >= deadline:
        return Result(status="limit", engine="assignment", message="The time limit was reached")
    try:
        a, b = linear_sum_assignment(costs)
    except ValueError as exc:
        if "infeasible" in str(exc):
            return infeasible
        raise
    values = dict.fromkeys(incidence, 0)
    for i, j in zip(a, b):
        values[keys[i, j]] = 1
    obj = dot(p.objective, values, p.offset)
    return Result(
        status="optimal",
        engine="assignment",
        values=values,
        objective=obj,
        bound=obj,
        gap=0,
        message="Found the optimal assignment",
        details={"method": "scipy-jonker-volgenant", "size": len(a)},
    )
