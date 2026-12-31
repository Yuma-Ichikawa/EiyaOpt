"""Sparse LP/MILP adapter. No model or solver state is shared across requests."""

import math
import threading
from time import perf_counter

from ...schema import Options, Problem, Result


def new_solver():
    import highspy as h

    s = h.Highs()
    s.setOptionValue("output_flag", False)
    s.setOptionValue("small_matrix_value", 1e-12)
    return s


def build(p: Problem):
    import highspy as h

    lp = h.HighsLp()
    lp.num_col_, lp.num_row_ = len(p.variables), len(p.constraints)
    lp.sense_ = h.ObjSense.kMaximize if p.sense == "max" else h.ObjSense.kMinimize
    lp.offset_ = p.offset
    ix = {v.name: i for i, v in enumerate(p.variables)}
    lp.col_cost_ = [p.objective.get(v.name, 0) for v in p.variables]
    lp.col_lower_ = [-math.inf if v.lb is None else v.lb for v in p.variables]
    lp.col_upper_ = [math.inf if v.ub is None else v.ub for v in p.variables]
    lower, upper = [], []
    mip = any(v.kind != "continuous" for v in p.variables)
    if mip:
        lp.integrality_ = [
            h.HighsVarType.kContinuous if v.kind == "continuous" else h.HighsVarType.kInteger
            for v in p.variables
        ]
    start, index, data = [0], [], []
    factors = []
    for r in p.constraints:
        # Prevent rows expressed in tiny units from disappearing inside the absolute tolerance.
        nonzero = [abs(c) for c in r.terms.values() if c]
        if r.rhs and not nonzero:
            nonzero.append(abs(r.rhs))
        smallest = min(nonzero, default=1.0)
        if smallest < 1e-12:
            raise ValueError(f"{r.name}: the right-hand side is too close to 0. Change the unit")
        factor = 2 ** max(0, math.ceil(math.log2(1e-3 / smallest)))
        if max(nonzero, default=0) * factor >= 1e15:
            raise ValueError(
                f"{r.name}: the coefficients differ too much in size. Change the units"
            )
        factors.append(factor)
        lower.append(r.rhs * factor if r.op != "<=" else -math.inf)
        upper.append(r.rhs * factor if r.op != ">=" else math.inf)
        for k, c in r.terms.items():
            if c:
                index.append(ix[k])
                data.append(c * factor)
        start.append(len(index))
    lp.row_lower_, lp.row_upper_ = lower, upper
    matrix = lp.a_matrix_
    matrix.format_ = h.MatrixFormat.kRowwise
    matrix.num_row_, matrix.num_col_ = lp.num_row_, lp.num_col_
    matrix.start_, matrix.index_, matrix.value_ = start, index, data
    return lp, mip, factors


def objective_scale(p: Problem) -> int:
    costs = [abs(c) for c in p.objective.values() if c]
    scale = max(0, math.ceil(math.log2(1e-4 / min(costs, default=1.0))))
    if max(costs, default=0) * 2**scale >= 1e15:
        raise ValueError("The objective coefficients differ too much in size. Change the units")
    return scale


def configure(s, p: Problem, o: Options, lp, **extra):
    """Apply the shared options and load the model."""
    import highspy as h

    for option, value in {
        "user_objective_scale": objective_scale(p),
        "threads": 1,
        "random_seed": o.seed,
        "mip_rel_gap": o.relative_gap,
        "mip_abs_gap": 0.0,
        "mip_feasibility_tolerance": 1e-7,
        **extra,
    }.items():
        if s.setOptionValue(option, value) != h.HighsStatus.kOk:
            raise ValueError(f"HiGHS option rejected: {option}")
    if s.passModel(lp) != h.HighsStatus.kOk:
        raise ValueError(
            "HiGHS rejected the model. Check the size and the units of the coefficients"
        )


class Unsupported(ValueError):
    """HiGHS cannot solve this quadratic model. The search over boxes can."""


def pass_hessian(s, p: Problem):
    """Attach a convex quadratic objective. Reject anything that is not provably convex."""
    import highspy as h
    import numpy as np

    ix = {v.name: i for i, v in enumerate(p.variables)}
    # HiGHS minimizes c'x + x'Qx/2. The caller has already normalized the sense.
    entries: dict[tuple[int, int], float] = {}
    for q in p.quadratic:
        i, j = sorted((ix[q.a], ix[q.b]))
        entries[i, j] = entries.get((i, j), 0.0) + q.c * (2 if i == j else 1)
    used = sorted({i for key in entries for i in key})
    if len(used) > 2000:
        raise Unsupported("Quadratic terms may contain at most 2,000 continuous variables")
    at = {i: n for n, i in enumerate(used)}
    dense = np.zeros((len(used), len(used)))
    for (i, j), c in entries.items():
        dense[at[i], at[j]] = dense[at[j], at[i]] = c
    spectrum = np.linalg.eigvalsh(dense)
    if spectrum[0] < -1e-9 * max(1.0, abs(spectrum[-1])):
        raise Unsupported(
            "The quadratic objective is not convex. Minimize a convex function or maximize a concave one"
        )
    hessian = h.HighsHessian()
    hessian.dim_ = len(p.variables)
    hessian.format_ = h.HessianFormat.kTriangular
    columns = [[] for _ in p.variables]
    for (i, j), c in entries.items():
        if c:
            columns[i].append((j, c))
    start, index, value = [0], [], []
    for column in columns:
        for j, c in sorted(column):
            index.append(j)
            value.append(c)
        start.append(len(index))
    hessian.start_, hessian.index_, hessian.value_ = start, index, value
    if s.passHessian(hessian) != h.HighsStatus.kOk:
        raise ValueError("HiGHS rejected the quadratic objective")


def sensitivity(s, p: Problem, factors) -> dict:
    """Shadow prices and reduced costs of an optimal LP, in the units of the model."""
    if len(p.constraints) + len(p.variables) > 5000:
        return {}
    solution = s.getSolution()
    if not solution.dual_valid:
        return {}
    return {
        "shadow_prices": {
            r.name: float(d) * f
            for r, d, f in zip(p.constraints, solution.row_dual, factors, strict=True)
        },
        "reduced_costs": {
            v.name: float(d) for v, d in zip(p.variables, solution.col_dual, strict=True)
        },
    }


_CONCURRENT_NONZEROS = 20_000  # smaller LPs finish before a second method has started
_METHODS = (
    ("dual-simplex", 0.0, {}),
    ("interior-point", 0.3, {"solver": "ipx"}),
    ("primal-simplex", 1.0, {"simplex_strategy": 4}),
)


def concurrent(p: Problem, o: Options, lp, deadline: float, cancel=None):
    """Run several LP methods at once and keep the first that finishes.

    No single method is best: simplex is ahead on network-like models, the interior point
    method, followed by crossover to a vertex, on many large ones.
    """
    import highspy as h

    final = (
        h.HighsModelStatus.kOptimal,
        h.HighsModelStatus.kInfeasible,
        h.HighsModelStatus.kUnbounded,
    )
    done, stop = threading.Event(), threading.Event()
    results: list[tuple] = []
    lock = threading.Lock()

    def member(name, options):
        s = new_solver()
        configure(s, p, o, lp, threads=1, **options)
        s.setOptionValue("time_limit", max(0.01, deadline - perf_counter()))
        for hook in ("cbSimplexInterrupt", "cbIpmInterrupt"):
            getattr(s, hook).subscribe(lambda e: e.interrupt() if stop.is_set() else None)
        s.HandleKeyboardInterrupt = False
        code = s.run()
        good = s.getModelStatus() in final
        with lock:
            if good and not stop.is_set():
                stop.set()
                results.insert(0, (s, code, name))
            else:
                results.append((s, code, name))
        if good:
            done.set()

    threads: list[threading.Thread] = []
    began = perf_counter()
    count = min(len(_METHODS), o.threads or 8)
    for name, delay, options in _METHODS[:count]:
        while perf_counter() - began < delay and not done.is_set():
            if (cancel and cancel.is_set()) or (threads and not threads[0].is_alive()):
                break
            done.wait(0.02)
        if done.is_set() or (cancel and cancel.is_set()):
            break
        threads.append(threading.Thread(target=member, args=(name, options), daemon=True))
        threads[-1].start()
    while not done.wait(0.02) and any(t.is_alive() for t in threads):
        if cancel and cancel.is_set():
            break
    stop.set()
    for t in threads:
        # The loser may be inside a factorization. It ends on its own and is ignored.
        t.join(timeout=0.5 if results else 10)
    with lock:
        return results[0] if results else None


def launch(s):
    """Run in a fresh thread. HiGHS binds its thread pool to the calling thread, and a
    host program may already have configured another number of threads there."""
    box = []
    thread = threading.Thread(target=lambda: box.append(s.run()), daemon=True)
    thread.start()
    # A timeout keeps the main thread responsive to Ctrl-C.
    while thread.is_alive():
        thread.join(0.2)
    return box[0]


def run(
    p: Problem, o: Options, deadline: float, *, cancel=None, emit=None, start=None, on_view=None
) -> Result:
    s = new_solver()
    start = perf_counter() if start is None else start
    if p.quadratic and p.sense == "max":
        flipped = p.model_copy(
            update={
                "sense": "min",
                "offset": -p.offset,
                "objective": {k: -c for k, c in p.objective.items()},
                "quadratic": [q.model_copy(update={"c": -q.c}) for q in p.quadratic],
            }
        )
        r = run(flipped, o, deadline, cancel=cancel)
        update = {
            key: -getattr(r, key) for key in ("objective", "bound") if getattr(r, key) is not None
        }
        return r.model_copy(update=update)
    lp, mip, factors = build(p)
    entries = sum(len(r.terms) for r in p.constraints)
    large = entries >= _CONCURRENT_NONZEROS and not mip and not p.quadratic
    if large and o.engine != "highs" and o.threads != 1:
        won = concurrent(p, o, lp, deadline, cancel)
        if won:
            r = interpret(won[0], p, won[1], mip, deadline, factors)
            r.details["method"] = won[2]
            return r
    configure(s, p, o, lp, threads=max(1, o.threads))
    if p.quadratic:
        if mip:
            raise Unsupported(
                "Products of continuous variables are not supported in models with integer variables"
            )
        pass_hessian(s, p)
    budget = deadline - perf_counter()
    if budget <= 0:
        return Result(engine="highs", status="limit", message="The time limit was reached")
    s.setOptionValue("time_limit", budget)
    if cancel is not None:

        def poll(event):
            if cancel.is_set():
                event.interrupt()

        for hook in ("cbSimplexInterrupt", "cbIpmInterrupt", "cbMipInterrupt"):
            getattr(s, hook).subscribe(poll)
    trace: list[dict] = []
    if mip:
        scale = 2.0 ** objective_scale(p)

        def improving(event):
            value = event.data_out.objective_function_value / scale
            bound = event.data_out.mip_dual_bound / scale
            known = math.isfinite(bound)
            trace.append({
                "t": round(perf_counter() - start, 4), "objective": value,
                "bound": bound if known else None,
                "gap": abs(value - bound) / max(1e-10, abs(value)) if known else None,
                "source": "highs",
            })  # fmt: skip
            if emit:
                emit(trace[-1])

        s.cbMipImprovingSolution += improving
    s.HandleKeyboardInterrupt = False
    code = launch(s)
    r = interpret(s, p, code, mip, deadline, factors)
    if trace:
        r.details["trace"] = trace
    return r


def conflict(p: Problem, deadline: float) -> dict:
    """Rows and bounds that contradict each other, if the continuous relaxation shows it.

    The multipliers that prove an LP infeasible name a contradictory set of rows. Rows are then
    dropped one by one as long as the rest still contradicts itself. A model that fails only
    because of integrality has no small explanation of this kind.
    """
    import highspy as h

    deadline = min(deadline, perf_counter() + 5)
    if perf_counter() >= deadline or len(p.constraints) > 1000:
        return {}
    lp, _, _ = build(p)
    lp.integrality_ = []
    lp.sense_ = h.ObjSense.kMinimize
    lp.col_cost_ = [0.0] * lp.num_col_
    s = new_solver()
    s.setOptionValue("presolve", "off")
    s.setOptionValue("threads", 1)
    if s.passModel(lp) != h.HighsStatus.kOk:
        return {}
    infinity = h.kHighsInf
    limits = list(zip(lp.row_lower_, lp.row_upper_, strict=True))
    inside = set(range(len(limits)))

    def contradictory() -> bool:
        s.setOptionValue("time_limit", s.getRunTime() + max(0.01, deadline - perf_counter()))
        launch(s)
        return s.getModelStatus() == h.HighsModelStatus.kInfeasible

    def drop(rows):
        for i in rows:
            s.changeRowBounds(i, -infinity, infinity)
        inside.difference_update(rows)

    if not contradictory():
        return {}
    status, known, ray = s.getDualRay()
    if status == h.HighsStatus.kOk and known:
        named = {i for i, v in enumerate(ray) if abs(v) > 1e-9}
        rest = inside - named
        drop(rest)
        if not contradictory():
            for i in rest:
                s.changeRowBounds(i, *limits[i])
            inside |= rest
    for i in sorted(inside):
        if perf_counter() >= deadline:
            break
        drop([i])
        if not contradictory():
            s.changeRowBounds(i, *limits[i])
            inside.add(i)
    rows = sorted(inside)
    if not rows:
        return {}
    # Bounds that matter: without them the remaining rows would fit together.
    names = {k for i in rows for k, c in p.constraints[i].terms.items() if c}
    out = {"conflict_rows": [p.constraints[i].name for i in rows], "conflict_bounds": []}
    if len(names) <= 200:
        index = {v.name: j for j, v in enumerate(p.variables)}
        for k in sorted(names, key=index.get):
            j = index[k]
            if perf_counter() >= deadline:
                break
            low, high = lp.col_lower_[j], lp.col_upper_[j]
            s.changeColBounds(j, -infinity, infinity)
            if not contradictory():
                out["conflict_bounds"].append(k)
                s.changeColBounds(j, low, high)
    return out


def interpret(s, p: Problem, code, mip: bool, deadline: float, factors=()) -> Result:
    import highspy as h

    ms, info = s.getModelStatus(), s.getInfo()
    S = h.HighsModelStatus
    meta = {
        "version": s.version(),
        "termination": s.modelStatusToString(ms),
        "nodes": info.mip_node_count if mip else None,
        "solver_seconds": s.getRunTime(),
    }

    def result(status, message, **kw):
        return Result(engine="highs", status=status, message=message, details=meta, **kw)

    if code == h.HighsStatus.kError:
        return result(
            "error",
            "HiGHS failed. Check the numbers in the model and any other HiGHS threads in this process",
        )
    if ms == S.kInfeasible:
        meta.update(conflict(p, deadline))
        names = ", ".join(meta.get("conflict_rows", [])[:3])
        return result(
            "infeasible",
            f"No feasible solution exists. Conflicting constraints: {names}"
            if names
            else "No feasible solution exists",
        )
    if ms == S.kUnbounded:
        return result(
            "unbounded", "The objective is unbounded. Check the bounds of the variables"
        )
    if ms == S.kUnboundedOrInfeasible:
        return result("infeasible_or_unbounded", "The model is infeasible or unbounded")
    if ms not in (
        S.kOptimal,
        S.kTimeLimit,
        S.kIterationLimit,
        S.kSolutionLimit,
        S.kInterrupt,
        S.kMemoryLimit,
        S.kObjectiveBound,
        S.kObjectiveTarget,
    ):
        return result("error", f"The solve did not finish ({meta['termination']})")
    solution = s.getSolution()
    bound = (
        info.mip_dual_bound if mip and math.isfinite(info.mip_dual_bound) and info.valid else None
    )
    if (
        not solution.value_valid
        or info.primal_solution_status != h.SolutionStatus.kSolutionStatusFeasible
    ):
        return result(
            "limit" if ms != S.kOptimal else "error",
            "No feasible solution was found",
            bound=bound,
        )
    x = {
        v.name: round(a) if v.kind != "continuous" and abs(a - round(a)) <= 1e-6 else a
        for v, a in zip(p.variables, solution.col_value)
    }
    gap = info.mip_gap if mip and math.isfinite(info.mip_gap) else None
    # A finished tree may leave a gap of rounding size.
    closed = ms == S.kOptimal and (not mip or gap is not None and gap <= 1e-8)
    if closed:
        gap = 0.0
    if not mip and closed:
        bound, gap = info.objective_function_value, 0.0
        if not p.quadratic:
            meta.update(sensitivity(s, p, factors))
    return result(
        "optimal" if closed else "feasible",
        "Found the optimal solution"
        if closed
        else "Found a feasible solution. Optimality is not proven",
        values=x,
        objective=info.objective_function_value,
        bound=bound,
        gap=gap,
    )
