"""Code written for other libraries, run with EiyaOpt."""

import itertools
import math
import random

import numpy as np
import pytest
import scipy.optimize
import scipy.sparse

from eiyaopt import Model, read_problem
from eiyaopt.compat import gurobi as gp
from eiyaopt.compat.gurobi import GRB
from eiyaopt.compat.scipy import linprog, milp


@pytest.fixture
def quiet():
    def make(name="test"):
        m = gp.Model(name)
        m.Params.OutputFlag = 0
        return m

    return make


def test_first_example(capsys):
    m = gp.Model("mip1")
    x = m.addVar(vtype=GRB.BINARY, name="x")
    y = m.addVar(vtype=GRB.BINARY, name="y")
    z = m.addVar(vtype=GRB.BINARY, name="z")
    m.setObjective(x + y + 2 * z, GRB.MAXIMIZE)
    m.addConstr(x + 2 * y + 3 * z <= 4, "c0")
    m.addConstr(x + y >= 1, "c1")
    m.optimize()
    assert m.Status == GRB.OPTIMAL and m.ObjVal == 3 and m.MIPGap == 0
    assert [(v.VarName, v.X) for v in m.getVars()] == [("x", 1), ("y", 0), ("z", 1)]
    assert "Best objective 3" in capsys.readouterr().out
    assert m.getObjective().getValue() == 3 and (x + 5 * z).getValue() == 6


def test_network_with_tuples(quiet):
    arcs, capacity = gp.multidict({("a", "b"): 10, ("a", "c"): 5, ("b", "d"): 7, ("c", "d"): 9})
    m = quiet()
    flow = m.addVars(arcs, ub=capacity, name="flow")
    assert flow["a", "b"].VarName == "flow[a,b]" and flow["a", "b"].UB == 10
    m.addConstrs((flow.sum("*", j) == flow.sum(j, "*") for j in "bc"), name="node")
    m.setObjective(flow.sum("a", "*"), GRB.MAXIMIZE)
    m.optimize()
    assert m.ObjVal == 12
    assert [c.ConstrName for c in m.getConstrs()] == ["node[b]", "node[c]"]
    assert m.getAttr("X", flow)["b", "d"] == 7
    assert arcs.select("*", "d") == [("b", "d"), ("c", "d")]
    costs = {("a", "b"): 2, ("c", "d"): 3}
    assert flow.prod(costs).getValue() == 2 * 7 + 3 * 5


def test_prices_and_changes(quiet):
    m = quiet()
    x, y = m.addVar(obj=3, name="x"), m.addVar(obj=2, name="y")
    a = m.addConstr(x + y <= 4, "a")
    b = m.addConstr(x + 3 * y <= 7, "b")
    m.addConstr(x <= 3)
    m.ModelSense = GRB.MAXIMIZE
    m.optimize()
    assert m.ObjVal == 11 and a.Pi == pytest.approx(2) and b.Pi == pytest.approx(0)
    assert b.Slack == pytest.approx(1) and x.RC == pytest.approx(0)
    a.RHS = 5
    m.optimize()
    assert m.ObjVal == pytest.approx(9 + 8 / 3)
    x.UB, y.LB = 1, 0.5
    m.chgCoeff(b, y, 1)
    m.optimize()
    assert m.ObjVal == pytest.approx(3 + 2 * 4)
    m.remove(b)
    m.setAttr("UB", [x, y], [2, 1])
    m.optimize()
    assert m.ObjVal == pytest.approx(8) and m.NumConstrs == 2


def test_growing_expression(quiet):
    m = quiet()
    x = m.addVars(4, vtype=GRB.INTEGER, ub=3, name="x")
    total = gp.LinExpr()
    for i in range(4):
        total += (i + 1) * x[i]
    total.addTerms([1.0, 2.0], [x[0], x[1]])
    total.add(x[3], 2)
    assert total.size() == 4 and total.getCoeff(0) == 2 and total.getVar(3) is x[3]
    m.addConstr(gp.quicksum(x.values()) <= 5)
    m.setObjective(total, GRB.MAXIMIZE)
    m.optimize()
    assert m.ObjVal == 3 * 6 + 2 * 4
    assert gp.LinExpr([1, 2], [x[0], x[3]]).getValue() == 6
    assert x[0].terms == {"x[0]": 1.0}  # a sum never changes its first variable


def test_general_constraints(quiet):
    m = quiet()
    x, y = m.addVar(lb=-5, ub=5, name="x"), m.addVar(lb=-5, ub=5, name="y")
    top, size = m.addVar(lb=-10, name="top"), m.addVar(name="size")
    m.addConstr(top == gp.max_(x, y, constant=1))
    m.addGenConstrAbs(size, x)
    m.addConstr(x + y == -1)
    m.setObjective(top + 0.1 * size)
    m.optimize()
    assert m.ObjVal == pytest.approx(1) and x.X == pytest.approx(0, abs=1e-6)

    m = quiet()
    a, b, c = (m.addVar(vtype=GRB.BINARY, name=k) for k in "abc")
    both, some = m.addVar(vtype=GRB.BINARY), m.addVar(vtype=GRB.BINARY)
    m.addGenConstrAnd(both, [a, b])
    m.addConstr(some == gp.or_(b, c))
    m.addConstr(a + b + c <= 2)
    m.setObjective(3 * both + 2 * some - a, GRB.MAXIMIZE)
    m.optimize()
    assert m.ObjVal == 4 and both.X == 1

    m = quiet()
    use, amount = m.addVar(vtype=GRB.BINARY), m.addVar(ub=100)
    m.addConstr(amount >= 20)
    m.addGenConstrIndicator(use, False, amount <= 10)
    m.addGenConstrIndicator(use, True, amount, GRB.LESS_EQUAL, 50)
    m.setObjective(amount - 5 * use, GRB.MAXIMIZE)
    m.optimize()
    assert m.ObjVal == pytest.approx(45)


def test_curves(quiet):
    m = quiet()
    x, y = m.addVar(ub=4, name="x"), m.addVar(lb=-GRB.INFINITY, name="y")
    m.addGenConstrPWL(x, y, [0, 1, 2, 4], [0, 3, 1, 5])
    m.addConstr(x <= 3)
    m.setObjective(y, GRB.MAXIMIZE)
    m.optimize()
    assert (m.ObjVal, x.X) == pytest.approx((3, 1))
    m = quiet()
    x, y = m.addVar(ub=2), m.addVar(ub=10)
    m.addGenConstrExp(x, y)
    m.addConstr(x * x + x * y <= 4)
    m.setObjective(y, GRB.MAXIMIZE)
    m.optimize()
    assert m.Status == GRB.OPTIMAL
    assert x.X**2 + x.X * math.exp(x.X) == pytest.approx(4, abs=1e-4)


def test_removed_functions_restrict_nothing(quiet):
    m = quiet()
    x, y = m.addVar(lb=-3, ub=3), m.addVar(lb=-10, ub=10)
    log = m.addGenConstrLog(x, y)
    m.setObjective(x)
    m.optimize()
    assert x.X > 0
    m.remove(log)
    m.optimize()
    assert x.X == -3 and not m.problem().definitions


def test_matrices(quiet):
    rng = np.random.default_rng(1)
    a, b, c = rng.integers(1, 9, (3, 5)), np.array([20, 25, 30]), rng.integers(1, 9, 5)
    m = quiet()
    x = m.addMVar(5, ub=4, vtype=GRB.INTEGER, name="x")
    m.addConstr(a @ x <= b, "cap")
    m.setObjective(c @ x, GRB.MAXIMIZE)
    m.optimize()
    assert (a @ x.X <= b + 1e-9).all() and c @ x.X == m.ObjVal
    assert m.getConstrByName("cap[2]").Sense == "<"
    sparse = quiet()
    y = sparse.addMVar(5, ub=4, vtype=GRB.INTEGER)
    sparse.addMConstr(scipy.sparse.csr_matrix(a), y, "<", b)
    sparse.setObjective(c @ y, GRB.MAXIMIZE)
    sparse.optimize()
    assert sparse.ObjVal == m.ObjVal
    m = quiet()
    w, cov = m.addMVar(4), np.cov(rng.normal(size=(4, 20)))
    m.addConstr(w.sum() == 1)
    m.setObjective(w @ cov @ w, GRB.MINIMIZE)
    m.optimize()
    ones = np.linalg.solve(cov, np.ones(4))
    if (ones > 0).all():
        assert w.X == pytest.approx(ones / ones.sum(), abs=1e-4)


def test_several_goals(quiet):
    m = quiet()
    x = m.addVars(3, vtype=GRB.INTEGER, ub=5, name="x")
    m.addConstr(x.sum() >= 6)
    m.setObjectiveN(2 * x[0] + 3 * x[1] + 2 * x[2], index=0, priority=2, reltol=0.1)
    m.setObjectiveN(x[0], index=1, priority=1, name="less of the first")
    m.optimize()
    assert m.Status == GRB.OPTIMAL and x[0].X == 0 and m.ObjVal == 13


def test_lazy_constraints(quiet):
    """The traveling salesman with subtours forbidden only where they appear."""
    rng = random.Random(5)
    n = 9
    points = [(rng.random(), rng.random()) for _ in range(n)]
    dist = {(i, j): math.dist(points[i], points[j]) for i in range(n) for j in range(i)}
    m = quiet()
    x = m.addVars(dist.keys(), obj=dist, vtype=GRB.BINARY, name="e")
    x.update({(j, i): x[i, j] for i, j in dist})
    m.addConstrs(x.sum(i, "*") == 2 for i in range(n))
    m.Params.LazyConstraints = 1

    def tour(edges):
        left, best = set(range(n)), None
        while left:
            part, todo = set(), [left.pop()]
            while todo:
                i = todo.pop()
                part.add(i)
                todo += [j for j in range(n) if (i, j) in edges and j not in part]
            left -= part
            best = min(best or part, part, key=len)
        return best

    def cut(model, where):
        if where == GRB.Callback.MIPSOL:
            values = model.cbGetSolution(x)
            part = tour({k for k, v in values.items() if v > 0.5})
            if len(part) < n:
                pairs = itertools.combinations(part, 2)
                model.cbLazy(gp.quicksum(x[i, j] for i, j in pairs) <= len(part) - 1)

    m.optimize(cut)
    best = min(
        sum(math.dist(points[a], points[b]) for a, b in itertools.pairwise((0, *p, 0)))
        for p in itertools.permutations(range(1, n))
    )
    assert m.ObjVal == pytest.approx(best) and m.NumConstrs == n


def test_states(quiet, tmp_path):
    m = quiet()
    x = m.addVar(name="x")
    assert m.Status == GRB.LOADED
    with pytest.raises(AttributeError):
        _ = x.X
    low, high = m.addConstr(x >= 5, "low"), m.addConstr(x <= 3, "high")
    other = m.addConstr(x <= 100, "other")
    m.optimize()
    assert m.Status == GRB.INFEASIBLE and m.SolCount == 0
    m.computeIIS()
    assert low.IISConstr and high.IISConstr and not other.IISConstr
    m.write(str(tmp_path / "conflict.ilp"))
    m.remove([high, low])
    m.setObjective(-x)
    m.optimize()
    assert m.ObjVal == -100
    for name in ("model.lp", "model.mps", "model.eiya", "model.json", "plan.sol"):
        m.write(str(tmp_path / name))
    assert "x 100" in (tmp_path / "plan.sol").read_text()
    again = gp.read(str(tmp_path / "model.lp"))
    again.Params.OutputFlag = 0
    again.optimize()
    assert again.ObjVal == -100 and read_problem(tmp_path / "model.mps").constraints
    with pytest.warns(UserWarning, match="no effect"):
        m.Params.Heuristics = 0.5
    with pytest.raises(gp.GurobiError):
        m.addVar(vtype="S")
    twice = quiet()
    twice.addVar(name="same"), twice.addVar(name="same")
    assert [v.VarName for v in twice.getVars()] == ["same", "same"]


@pytest.mark.parametrize("seed", range(30))
def test_scipy(seed):
    rng = np.random.default_rng(seed)
    n, k = rng.integers(2, 7), rng.integers(1, 5)
    a, c = rng.integers(-3, 9, (k, n)).astype(float), rng.integers(-9, 9, n)
    low, high = np.full(k, -np.inf), rng.integers(5, 40, k).astype(float)
    low[0] = high[0] - rng.integers(0, 9)
    whole = rng.integers(0, 2, n)
    bounds = scipy.optimize.Bounds(-rng.integers(0, 3, n), rng.integers(1, 7, n))
    rows = scipy.optimize.LinearConstraint(a, low, high)
    ours = milp(c, integrality=whole, bounds=bounds, constraints=rows)
    theirs = scipy.optimize.milp(c, integrality=whole, bounds=bounds, constraints=rows)
    assert ours.status == theirs.status
    if theirs.success:
        assert ours.fun == pytest.approx(theirs.fun, abs=1e-6)
        assert (a @ ours.x <= high + 1e-6).all() and (a @ ours.x >= low - 1e-6).all()
    options = {"A_ub": a[1:], "b_ub": high[1:], "A_eq": a[:1], "b_eq": high[:1], "bounds": (0, 9)}
    options = {k: v for k, v in options.items() if not hasattr(v, "size") or v.size}
    ours, theirs = linprog(c, **options), scipy.optimize.linprog(c, **options)
    assert ours.status == theirs.status
    assert not theirs.success or ours.fun == pytest.approx(theirs.fun, abs=1e-6)


def test_cvxpy():
    cp = pytest.importorskip("cvxpy")
    from eiyaopt.compat.cvxpy import EIYAOPT

    rng = np.random.default_rng(3)
    a, b, c = rng.integers(1, 9, (4, 6)), np.array([20, 25, 30, 22]), rng.integers(1, 9, 6)
    x, y = cp.Variable(6, integer=True), cp.Variable(6, boolean=True)
    limits = [a @ x <= b, x >= 0, x <= 5 * y, cp.sum(y) <= 3]
    problem = cp.Problem(cp.Maximize(c @ x + 1), limits)
    problem.solve(solver=EIYAOPT(), time_limit=20)
    assert problem.status == "optimal"
    ours = problem.value
    assert ours == pytest.approx(problem.solve(solver="HIGHS")) == pytest.approx(ours)
    assert cp.Problem(cp.Minimize(x[0]), [x >= 3, x <= 2]).solve(solver=EIYAOPT()) == np.inf


def test_arrays():
    rng = np.random.default_rng(0)
    cost = rng.integers(1, 20, (4, 4))
    m = Model("assign")
    x = m.array((4, 4), "binary", name="pick")
    m.add(x.sum(axis=0) == 1, "task").add(x.sum(axis=1) == 1, "person")
    m.minimize((cost * x).sum())
    r = m.solve()
    rows, columns = scipy.optimize.linear_sum_assignment(cost)
    assert r.objective == cost[rows, columns].sum() == (cost * r[x]).sum()
    assert r[x].shape == (4, 4) and r[x.T][0, 1] == r[x][1, 0]
    m = Model("matrix")
    y = m.array(3, lb=[-1, 0, None], ub=[1, 2, 3])
    a = scipy.sparse.csr_matrix([[1.0, 2, 0], [0, 1, 1]])
    m.add(a @ y <= [3, 2.5], "a").add(y[2] >= -4)
    m.maximize(np.array([1, 1, 1]) @ y - y @ np.diag([0, 1, 0]) @ y)
    r = m.solve()
    assert r.status == "optimal" and (a @ r[y] <= np.array([3, 2.5]) + 1e-6).all()
    assert r[y @ y] == pytest.approx(r[y] @ r[y])
    assert r[{"a": y[0] + 1}] == {"a": r[y[0]] + 1}
    with pytest.raises(ValueError, match="do not match"):
        _ = np.ones(4) @ y
    with pytest.raises(TypeError):
        bool(y <= 3)
