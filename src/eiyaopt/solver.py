"""Conservative structural recognition and checked solver dispatch."""

from __future__ import annotations

import math
from time import perf_counter

from .engines import assignment, balance, highs, interval, knapsack, parity
from .schema import Engine, Options, Problem, Result
from .verify import verify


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
                message=f"制約 {row} を満たせません",
                details={"conflict_rows": [row]},
            )
        if not items:
            continue
        remaining = deadline - perf_counter()
        if remaining <= 0:
            return Result(status="limit", engine="knapsack", message="時間制限に達しました")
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
        message="ナップサックの最適解を求めました"
        if not loss
        else "時間制限内に実行可能解を取得しました",
        details={"method": ",".join(sorted(methods)), "blocks": len(packs)},
    )


_SPECIAL = {
    "knapsack": (_packs, _solve_packs),
    "assignment": (assignment.recognize, assignment.run),
    "interval": (interval.recognize, interval.run),
    "balance": (balance.recognize, balance.run),
    "parity": (parity.recognize, parity.run),
}


def _dispatch(p: Problem, o: Options, deadline: float):
    fallback = None
    for key, (recognize, run) in _SPECIAL.items():
        if o.engine not in ("auto", key):
            continue
        structure = recognize(p)
        if structure is None:
            if o.engine == key:
                raise ValueError(
                    f"このモデルは {key} の適用条件を満たしません。auto を選択してください"
                )
            continue
        try:
            return run(p, structure, deadline)
        except knapsack.Unsupported as e:
            if o.engine != "auto":
                raise
            fallback = str(e)
    r = highs.run(p, o, deadline)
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
) -> Result:
    """Solve a model and independently check every returned incumbent."""
    start = perf_counter()
    o = Options(engine=engine, time_limit=time_limit, relative_gap=relative_gap, seed=seed)
    p = Problem.model_validate(model)
    r = _dispatch(p, o, start + o.time_limit)
    if r.status in ("optimal", "feasible"):
        check = verify(p, r.values)
        agrees = (
            check.objective == r.objective
            if r.engine != "highs"
            else (
                check.objective is not None
                and r.objective is not None
                and math.isclose(check.objective, r.objective, rel_tol=1e-10, abs_tol=1e-6)
            )
        )
        if not check.valid or not agrees:
            r = Result(
                status="error",
                engine=r.engine,
                message="元モデルでの検算に失敗しました。係数の単位を確認してください",
                details={"violations": check.violations, "reported_objective": r.objective},
            )
        else:
            r = r.model_copy(update={"objective": check.objective})
            r.details["max_violation"] = check.max_violation
            r.details["verified"] = True
    return r.model_copy(update={"elapsed": perf_counter() - start})
