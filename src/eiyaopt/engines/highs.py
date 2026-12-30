"""Sparse LP/MILP adapter. No model or solver state is shared across requests."""

import math
from time import perf_counter

from ..schema import Options, Problem, Result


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
    for r in p.constraints:
        # Prevent rows expressed in tiny units from disappearing inside the absolute tolerance.
        nonzero = [abs(c) for c in r.terms.values() if c]
        if r.rhs and not nonzero:
            nonzero.append(abs(r.rhs))
        smallest = min(nonzero, default=1.0)
        if smallest < 1e-12:
            raise ValueError(f"{r.name}: 右辺が小さすぎます。単位を変更してください")
        factor = 2 ** max(0, math.ceil(math.log2(1e-3 / smallest)))
        if max(nonzero, default=0) * factor >= 1e15:
            raise ValueError(f"{r.name}: 係数の桁差が大きすぎます。単位を変更してください")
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
    return lp, mip


def run(p: Problem, o: Options, deadline: float) -> Result:
    import highspy as h

    s = new_solver()
    lp, mip = build(p)
    costs = [abs(c) for c in p.objective.values() if c]
    scale = max(0, math.ceil(math.log2(1e-4 / min(costs, default=1.0))))
    if max(costs, default=0) * 2**scale >= 1e15:
        raise ValueError("目的係数の桁差が大きすぎます。単位を変更してください")
    for option, value in (
        ("user_objective_scale", scale),
        ("threads", 1),
        ("random_seed", o.seed),
        ("mip_rel_gap", o.relative_gap),
        ("mip_abs_gap", 0.0),
        ("mip_feasibility_tolerance", 1e-7),
    ):
        if s.setOptionValue(option, value) != h.HighsStatus.kOk:
            raise ValueError(f"HiGHS option rejected: {option}")
    if s.passModel(lp) != h.HighsStatus.kOk:
        raise ValueError(
            "HiGHS がモデルを受理できませんでした。係数の桁数や単位を確認してください"
        )
    budget = deadline - perf_counter()
    if budget <= 0:
        return Result(engine="highs", status="limit", message="時間制限に達しました")
    s.setOptionValue("time_limit", budget)
    code = s.run()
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
            "HiGHS の実行に失敗しました。既存の HiGHS スレッド設定との競合やモデルの数値を確認してください",
        )
    if ms == S.kInfeasible:
        # Light IIS strategy only. A failed attempt is not a proof of any one row's guilt.
        if perf_counter() < deadline and len(p.constraints) <= 2000:
            status, iis = s.getIis()
            if status == h.HighsStatus.kOk and iis.valid_:
                meta["conflict_rows"] = [p.constraints[i].name for i in iis.row_index_]
                meta["conflict_bounds"] = [p.variables[i].name for i in iis.col_index_]
        names = "、".join(meta.get("conflict_rows", [])[:3])
        return result(
            "infeasible",
            "実行可能解がありません" + (f"。関連する制約は {names} です" if names else ""),
        )
    if ms == S.kUnbounded:
        return result("unbounded", "目的関数が非有界です。変数の上下限を確認してください")
    if ms == S.kUnboundedOrInfeasible:
        return result("infeasible_or_unbounded", "実行不可能または非有界です")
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
        return result("error", f"求解を完了できませんでした ({meta['termination']})")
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
            "実行可能解を取得できませんでした",
            bound=bound,
        )
    x = {
        v.name: round(a) if v.kind != "continuous" and abs(a - round(a)) <= 1e-6 else a
        for v, a in zip(p.variables, solution.col_value)
    }
    gap = info.mip_gap if mip and math.isfinite(info.mip_gap) else None
    closed = ms == S.kOptimal and (not mip or gap == 0)
    if not mip and closed:
        bound, gap = info.objective_function_value, 0.0
    return result(
        "optimal" if closed else "feasible",
        "最適解を求めました" if closed else "実行可能解があります。最適性は未確定です",
        values=x,
        objective=info.objective_function_value,
        bound=bound,
        gap=gap,
    )
