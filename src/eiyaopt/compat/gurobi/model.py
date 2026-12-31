"""The model: building, changing, solving and reading answers."""

from __future__ import annotations

import itertools
from collections.abc import Mapping
from fnmatch import fnmatch
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from ... import functions
from ... import model as modelling
from ...arrays import Array, Relations
from ...definitions import complete, needed
from ...export import export
from ...expressions import Expr, Relation, _scalar
from ...expressions import Var as Plain
from ...io import read_problem
from ...schema import Constraint, Goal, Problem, Product
from ...solver import solve
from .attributes import read_attribute, write_attribute
from .constants import CODES, GRB, KINDS, OPS, GurobiError, finite
from .expressions import LinExpr, MVar, Var, quicksum
from .limits import Constr, General, Tie, abs_, and_, max_, min_, or_
from .parameters import Env, Parameters
from .tuples import tupledict


class _Owner(modelling.Model):
    """The model of EiyaOpt behind a model of this interface."""

    def __init__(self, front: Model, name: str):
        super().__init__(name)
        self.front = front


class Model:
    def __init__(self, name: str = "", env: Env | None = None):
        self._m = _Owner(self, name.strip() or "model")
        self._vars: list[Var] = []
        self._by_name: dict[str, Var] = {}
        self._constrs: list[Constr] = []
        self._goal, self._sense, self._more = None, GRB.MINIMIZE, []
        self._result, self._rows, self._values, self._conflict = None, [], {}, []
        self._row_names: dict[int, str] = {}
        self._lazy: list | None = None
        self.Params = Parameters()
        for key, value in (env.params if env else {}).items():
            setattr(self.Params, key, value)

    # Building

    @property
    def ModelName(self) -> str:
        return self._m.name

    def _unique(self, label: str, used) -> str:
        """A name for the solver: the given one, unless it is missing, taken or unusual."""
        label = str(label).strip()
        if not label or not label.isprintable() or len(label) > 200:
            label = f"C{len(used)}"
        base, i = label, 2
        while label in used:
            label, i = f"{base}~{i}", i + 1
        return label

    def addVar(
        self, lb=0.0, ub=GRB.INFINITY, obj=0.0, vtype=GRB.CONTINUOUS, name="", column=None
    ) -> Var:
        if vtype not in KINDS:
            raise GurobiError(f"Variables of type {vtype} are not supported")
        internal = self._unique(name, self._by_name)
        label = str(name) or internal
        self._m.var(internal, KINDS[vtype], lb=0 if vtype == "B" else None)
        var = Var(self, internal, label, vtype, lb, 1.0 if vtype == "B" else ub, _scalar(obj))
        self._vars.append(var)
        self._by_name[internal] = var
        return var

    def addVars(
        self, *indices, lb=0.0, ub=GRB.INFINITY, obj=0.0, vtype=GRB.CONTINUOUS, name="C"
    ) -> tupledict:
        sets = [range(s) if isinstance(s, int) else list(s) for s in indices]
        if len(sets) == 1:
            keys = sets[0]
        else:
            keys = [
                tuple(itertools.chain(*(k if isinstance(k, tuple) else (k,) for k in key)))
                for key in itertools.product(*sets)
            ]

        def pick(option, i, key):
            if isinstance(option, Mapping):
                return option[key]
            return option[i] if isinstance(option, (list, tuple, np.ndarray)) else option

        out = tupledict()
        for i, key in enumerate(keys):
            position = ",".join(map(str, key)) if isinstance(key, tuple) else str(key)
            label = name[i] if isinstance(name, (list, tuple)) else f"{name}[{position}]"
            options = (pick(x, i, key) for x in (lb, ub, obj, vtype))
            out[key] = self.addVar(*options, name=label)
        return out

    def addMVar(
        self, shape, lb=0.0, ub=GRB.INFINITY, obj=0.0, vtype=GRB.CONTINUOUS, name=""
    ) -> MVar:
        shape = (shape,) if isinstance(shape, int) else tuple(shape)
        options = [
            np.broadcast_to(np.asarray(x, dtype=object), shape) for x in (lb, ub, obj, vtype)
        ]
        items = np.empty(shape, dtype=object)
        for i in np.ndindex(shape):
            label = f"{name}[{','.join(map(str, i))}]" if name else ""
            items[i] = self.addVar(*(x[i] for x in options), name=label)
        return MVar(items)

    def addConstr(self, rule, name: str = ""):
        if isinstance(rule, Tie):
            return self._general(rule.y, rule.general, name)
        if isinstance(rule, Relations):
            rules = [self.addConstr(r, f"{name}[{at}]" if name else "") for at, r in rule]
            return rules
        if isinstance(rule, bool | np.bool_):
            raise GurobiError("This limit compares two numbers. It has no variables")
        if not isinstance(rule, Relation):
            raise GurobiError("Write a limit such as x + y <= 3")
        constr = Constr(self, rule, name or f"R{len(self._constrs)}")
        self._constrs.append(constr)
        return constr

    addLConstr = addQConstr = addConstr

    def addConstrs(self, rules, name: str = "") -> tupledict:
        out = tupledict()
        frame = getattr(rules, "gi_frame", None)
        for i, rule in enumerate(rules):
            key = i
            if frame is not None:
                # The keys are the loop variables of the generator, in the order of the loops.
                local = {k: v for k, v in frame.f_locals.items() if not k.startswith(".")}
                order = [k for k in rules.gi_code.co_varnames if k in local]
                key = tuple(local[k] for k in order)
                key = key[0] if len(key) == 1 else key
            position = ",".join(map(str, key)) if isinstance(key, tuple) else str(key)
            out[key] = self.addConstr(rule, f"{name}[{position}]" if name else "")
        return out

    def addRange(self, expr, lower: float, upper: float, name: str = "") -> list[Constr]:
        name = name or f"R{len(self._constrs)}"
        return [self.addConstr(expr >= lower, f"{name}_low"), self.addConstr(expr <= upper, name)]

    def addMConstr(self, a, x, sense: str, b, name: str = ""):
        x = MVar(np.array(self._vars, dtype=object)) if x is None else x
        left = a @ x
        return self.addConstr(
            left <= b if sense[0] == "<" else left >= b if sense[0] == ">" else left == b, name
        )

    # General constraints

    def _equal(self, y, x, name: str) -> Constr:
        return self.addConstr(LinExpr(y) == x, name)

    def _general(self, y, general: General, name: str) -> Constr:
        items = general.arguments
        if general.function in ("max", "min"):
            pick = functions.maximum if general.function == "max" else functions.minimum
            return self._equal(y, pick(*items) if len(items) > 1 else items[0], name)
        if general.function == "abs":
            return self._equal(y, functions.absolute(items[0]), name)
        name = name or f"R{len(self._constrs)}"
        total, y = quicksum(items), LinExpr(y)
        if general.function == "and":
            self.addConstr(total - len(items) + 1 <= y, f"{name}_all")
            out = [self.addConstr(y <= b, f"{name}_{i}") for i, b in enumerate(items)]
            return out[0]
        self.addConstr(total >= y, f"{name}_any")
        out = [self.addConstr(y >= b, f"{name}_{i}") for i, b in enumerate(items)]
        return out[0]

    def addGenConstrMax(self, y, items, constant=None, name=""):
        return self._general(y, max_(items, constant=constant), name)

    def addGenConstrMin(self, y, items, constant=None, name=""):
        return self._general(y, min_(items, constant=constant), name)

    def addGenConstrAbs(self, y, x, name=""):
        return self._general(y, abs_(x), name)

    def addGenConstrAnd(self, y, items, name=""):
        return self._general(y, and_(items), name)

    def addGenConstrOr(self, y, items, name=""):
        return self._general(y, or_(items), name)

    def addGenConstrIndicator(self, switch: Var, active, left, sense=None, right=None, name=""):
        """If switch equals active, the limit holds. It needs finite bounds for its variables."""
        rule = left
        if not isinstance(rule, Relation):
            rule = Relation(LinExpr(left) - right, OPS[sense])
        self._sync()
        before = set(self._m._rows)
        try:
            self._m.indicator(self._plain(switch), rule, active=int(active))
        except ValueError as exc:
            raise GurobiError(str(exc)) from exc
        made = [self._m._rows.pop(k) for k in list(self._m._rows) if k not in before]
        name = name or f"R{len(self._constrs)}"
        out = []
        for row in made:
            expr = LinExpr(self._m, dict(row.terms), -row.rhs)
            out.append(self.addConstr(Relation(expr, row.op), name + "_" * len(out)))
        return out[0]

    def addGenConstrPWL(self, x, y, xs, ys, name=""):
        """y = f(x) along straight lines between the points."""
        points = len(xs)
        weight = [self.addVar(ub=1) for _ in range(points)]
        part = [self.addVar(vtype=GRB.BINARY) for _ in range(points - 1)]
        name = name or f"R{len(self._constrs)}"
        self.addConstr(quicksum(weight) == 1, f"{name}_weights")
        self.addConstr(quicksum(part) == 1, f"{name}_part")
        for i, w in enumerate(weight):
            self.addConstr(w <= quicksum(part[max(0, i - 1) : i + 1]), f"{name}_{i}")
        self.addConstr(quicksum(c * w for c, w in zip(xs, weight, strict=True)) == x, f"{name}_x")
        return self.addConstr(
            quicksum(c * w for c, w in zip(ys, weight, strict=True)) == y, f"{name}_y"
        )

    def addGenConstrExp(self, x, y, name="", options=""):
        return self._equal(y, functions.exp(x), name)

    def addGenConstrLog(self, x, y, name="", options=""):
        return self._equal(y, functions.log(x), name)

    def addGenConstrPow(self, x, y, a, name="", options=""):
        return self._equal(y, x**a, name)

    def addGenConstrSin(self, x, y, name="", options=""):
        return self._equal(y, functions.sin(x), name)

    def addGenConstrCos(self, x, y, name="", options=""):
        return self._equal(y, functions.cos(x), name)

    # Goals

    def setObjective(self, expr, sense: int | None = None):
        for v in self._vars:
            v.Obj = 0.0
        self._goal = LinExpr(expr) if not isinstance(expr, Array) else LinExpr(expr.sum())
        if sense is not None:
            self._sense = sense

    def setObjectiveN(
        self, expr, index: int, priority=0, weight=1.0, abstol=1e-6, reltol=0.0, name=""
    ):
        """Goals of equal priority are added up. The others are pursued in order."""
        goal = SimpleNamespace(
            expr=LinExpr(expr), index=index, priority=priority, weight=weight, reltol=reltol,
            name=name or f"goal {index}",
        )  # fmt: skip
        self._more = [g for g in self._more if g.index != index] + [goal]

    @property
    def ModelSense(self) -> int:
        return self._sense

    @ModelSense.setter
    def ModelSense(self, sense: int):
        self._sense = sense

    def getObjective(self, index: int | None = None) -> LinExpr:
        if index is not None and self._more:
            return next(g.expr for g in self._more if g.index == index)
        return self._first()

    def _first(self) -> LinExpr:
        """The objective, together with the coefficients that variables were given."""
        own = [v.Obj * v for v in self._vars if v.Obj]
        return quicksum([*([self._goal] if self._goal is not None else []), *own])

    def _objective_terms(self) -> dict:
        return self._first().terms

    # Changes

    def update(self):
        """Changes count at once."""

    def remove(self, items):
        if isinstance(items, (Constr, Var)):
            items = [items]
        elif isinstance(items, Mapping):
            items = list(items.values())
        for item in list(items):
            if isinstance(item, Var):
                self._vars.remove(item)
                del self._by_name[item.name], self._m._vars[item.name]
                if any(item.name in c.expr.names() for c in self._constrs):
                    raise GurobiError("Remove the constraints of a variable first")
            else:
                self._constrs = [c for c in self._constrs if c is not item]

    def getVars(self) -> list[Var]:
        return list(self._vars)

    def getConstrs(self) -> list[Constr]:
        return list(self._constrs)

    def getVarByName(self, name: str) -> Var | None:
        return next((v for v in self._vars if v.VarName == name), None)

    def getConstrByName(self, name: str) -> Constr | None:
        return next((c for c in self._constrs if c.ConstrName == name), None)

    def getRow(self, constr: Constr) -> LinExpr:
        return quicksum([constr.expr, -constr.expr.constant])

    def chgCoeff(self, constr: Constr, var: Var, value: float):
        now = constr.expr.terms.get(var.name, 0.0)
        constr.expr = constr.expr + (float(value) - now) * var

    def setParam(self, name: str, value, verbose=True):
        setattr(self.Params, name, value)

    def setAttr(self, name: str, items, values=None):
        if values is None:
            return write_attribute(self, name, items)
        pairs = items.items() if isinstance(items, Mapping) else enumerate(items)
        for key, item in pairs:
            write_attribute(
                item, name, values[key] if isinstance(values, (Mapping, list)) else values
            )
        return None

    def getAttr(self, name: str, items=None):
        if items is None:
            if name.lower() == "x":
                return [v.X for v in self._vars]
            if name.lower() == "pi":
                return [c.Pi for c in self._constrs]
            return read_attribute(self, name)
        if isinstance(items, Mapping):
            return tupledict((k, read_attribute(v, name)) for k, v in items.items())
        return [read_attribute(v, name) for v in items]

    def printAttr(self, name: str, filter: str = "*"):
        for v in self._vars:
            if (x := read_attribute(v, name)) and fnmatch(v.VarName, filter):
                print(f"{v.VarName:>20} {x:12g}")

    # Solving

    def _plain(self, var: Var):
        return Plain(self._m, var.name)

    def _sync(self):
        for v in self._vars:
            lb, ub = finite(v.LB), finite(v.UB)
            if v.VType == "B":
                lb, ub = max(0.0, lb or 0.0), 1.0 if ub is None else min(1.0, ub)
            if lb is not None and ub is not None and lb > ub:
                raise GurobiError(f"{v.VarName}: the lower bound exceeds the upper bound")
            old = self._m._vars[v.name]
            kind = KINDS[v.VType]
            if (old.kind, old.lb, old.ub) != (kind, lb, ub):
                update = {"kind": kind, "lb": lb, "ub": ub}
                self._m._vars[v.name] = old.model_copy(update=update)

    def problem(self) -> Problem:
        """The model in the form of EiyaOpt."""
        if not self._vars:
            raise GurobiError("The model has no variables")
        self._sync()
        m, used, rows = self._m, set(), []
        self._row_names = {}
        for c in self._constrs:
            expr = m.lower(c.expr)
            name = self._unique(c.ConstrName, used)
            used.add(name)
            self._row_names[id(c)] = name
            rows.append(Constraint(name=name, terms=expr.terms, op=c._op, rhs=-expr.constant))
        self._rows = rows
        first, goals = self._goals()
        goal = m.finish(first)
        # Functions of removed constraints must not restrict their arguments any longer.
        names = {*goal.names()}.union(*(r.terms for r in rows), *(g.objective for g in goals))
        definitions = needed(m.made.values(), names)
        made = {d.variable for d in definitions}
        return Problem(
            name=m.name,
            sense="min" if self._sense == GRB.MINIMIZE else "max",
            variables=[
                *m._vars.values(),
                *(v for v in m.variables() if v.name in made),
            ],
            definitions=definitions,
            objective=goal.terms,
            offset=goal.constant,
            quadratic=[Product(a=a, b=b, c=c) for (a, b), c in goal.quad.items()],
            constraints=rows,
            goals=goals,
        )

    def _goals(self) -> tuple[Expr, list[Goal]]:
        if not self._more:
            return self._first(), []
        sense = "min" if self._sense == GRB.MINIMIZE else "max"
        levels = sorted({g.priority for g in self._more}, reverse=True)
        out, before = [], 0.0
        for level in levels:
            same = [g for g in self._more if g.priority == level]
            out.append((same[0].name, quicksum(g.weight * g.expr for g in same), before))
            before = max(g.reltol for g in same)
        goals = []
        for name, expr, within in out[1:]:
            plain = self._m.lower(expr)
            goals.append(
                Goal(
                    name=name, sense=sense, objective=plain.terms, offset=plain.constant,
                    within=min(1.0, within),
                )
            )  # fmt: skip
        return out[0][1], goals

    def optimize(self, callback=None):
        """Solve. With a callback, lazy constraints are added until none is violated."""
        options = self.Params.options()
        start = {v.name: v.Start for v in self._vars}
        begin = start if all(x is not None for x in start.values()) else None
        added = len(self._constrs)
        spent = 0.0
        while True:
            p = self.problem()
            left = options | {"time_limit": max(1e-3, options["time_limit"] - spent)}
            try:
                r = solve(p, start=begin, **left)
            except ValueError as exc:
                if begin is None or "start from" not in str(exc):
                    raise GurobiError(str(exc)) from exc
                begin = None  # like Gurobi, go on without a start that breaks a limit
                continue
            spent += r.elapsed
            self._keep(p, r)
            if callback is None or not r.values:
                break
            begin, self._lazy = None, []
            callback(self, GRB.Callback.MIPSOL)
            new, self._lazy = self._lazy, None
            if not new:
                break
            for rule in new:
                self.addConstr(rule)
        self._result = r.model_copy(update={"elapsed": spent})
        lazies = len(self._constrs) - added
        if lazies:  # they belong to this run only
            self._constrs = self._constrs[:added]
        if self.Params.loud:
            self._report(p, self._result, lazies)

    def _keep(self, p: Problem, r):
        self._result = r
        self._values = dict(complete(p, r.values)) if r.values else {}

    def _report(self, p, r, lazies: int):
        whole = sum(v.kind != "continuous" for v in p.decisions)
        more = f" and {lazies} lazy ones" if lazies else ""
        print(
            f"EiyaOpt: {len(p.decisions)} variables ({whole} integer),"
            f" {len(p.constraints) - lazies} constraints{more}"
        )
        if r.objective is not None:
            bound = "-" if r.bound is None else f"{r.bound:.10g}"
            print(
                f"Best objective {r.objective:.10g}, best bound {bound}, {r.elapsed:.2f} seconds"
            )
        print(f"Status: {r.status}")

    def cbGetSolution(self, items):
        if isinstance(items, Var):
            return items.X
        if isinstance(items, Mapping):
            return tupledict((k, v.X) for k, v in items.items())
        return items.X if isinstance(items, MVar) else [v.X for v in items]

    def cbGet(self, what: int):
        if what in (GRB.Callback.MIPSOL_OBJ, GRB.Callback.MIPSOL_OBJBST):
            return self.ObjVal
        if what == GRB.Callback.MIPSOL_OBJBND:
            return self.ObjBound
        raise GurobiError("This information is not available")

    def cbLazy(self, rule, sense=None, rhs=None):
        if self._lazy is None:
            raise GurobiError("cbLazy works inside a callback only")
        if not isinstance(rule, Relation):
            rule = Relation(LinExpr(rule) - rhs, OPS[sense])
        self._lazy.append(rule)

    # Answers

    def _known(self) -> dict:
        if not self._values:
            raise AttributeError("There is no solution. Look at Status")
        return self._values

    def _prices(self) -> dict:
        prices = (self._result.details if self._result else {}).get("shadow_prices")
        if prices is None:
            raise AttributeError("Prices exist for solved linear programs only")
        return {r.name: prices.get(r.name, 0.0) for r in self._rows}

    def _row_of(self, c: Constr) -> str:
        return self._row_names[id(c)]

    @property
    def Status(self) -> int:
        if self._result is None:
            return GRB.LOADED
        r = self._result
        if r.status in CODES:
            return CODES[r.status]
        gap = self.Params.options()["relative_gap"]
        if r.gap is not None and r.gap <= gap:
            return GRB.OPTIMAL
        return GRB.TIME_LIMIT

    status = Status

    def _answer(self, name: str):
        value = getattr(self._result, name, None)
        if value is None:
            raise AttributeError(f"There is no {name} yet")
        return value

    ObjVal = objVal = property(lambda self: float(self._answer("objective")))
    ObjBound = objBound = property(lambda self: float(self._answer("bound")))
    MIPGap = property(lambda self: float(self._answer("gap")))
    Runtime = property(lambda self: self._answer("elapsed"))
    NodeCount = property(lambda self: float(self._result.details.get("nodes") or 0))
    SolCount = property(lambda self: int(bool(self._values)))
    NumVars = property(lambda self: len(self._vars))
    NumConstrs = property(lambda self: len(self._constrs))
    NumBinVars = property(lambda self: sum(v.VType == "B" for v in self._vars))
    NumIntVars = property(lambda self: sum(v.VType != "C" for v in self._vars))
    IsMIP = property(lambda self: int(self.NumIntVars > 0))
    result = property(lambda self: self._result, doc="The complete answer of EiyaOpt")

    def computeIIS(self):
        """Mark a small set of limits that contradict each other with IISConstr."""
        if self._result is None or self._result.status != "infeasible":
            self._keep(self.problem(), solve(self.problem(), **self.Params.options()))
        names = self._result.details.get("conflict_rows") or []
        if not names:
            raise GurobiError("No conflict was found")
        self._conflict = [c for c in self._constrs if self._row_of(c) in names]

    def write(self, file: str):
        path = Path(file)
        forms = {".lp": "lp", ".mps": "mps", ".json": "json", ".eiya": "text", ".py": "python"}
        kind = path.suffix.lower()
        if kind == ".sol":
            lines = [f"# Objective value = {self.ObjVal:.17g}"]
            lines += [f"{v.VarName} {v.X:.17g}" for v in self._vars]
            path.write_text("\n".join(lines) + "\n", encoding="utf8")
        elif kind == ".ilp":
            rows = [
                r for c, r in zip(self._constrs, self._rows, strict=True) if c in self._conflict
            ]
            p = self.problem().model_copy(update={"constraints": rows})
            path.write_text(export(p, "lp"), encoding="utf8")
        elif kind in forms:
            path.write_text(export(self.problem(), forms[kind]), encoding="utf8")
        else:
            raise GurobiError(f"The file format {kind} is not supported")

    def copy(self) -> Model:
        return _from_problem(self.problem())

    def dispose(self):
        """Nothing to release."""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def __repr__(self) -> str:
        return f"<Model {self._m.name}: {self.NumVars} variables, {self.NumConstrs} constraints>"


def _from_problem(p: Problem) -> Model:
    m = Model(p.name)
    letters = {v: k for k, v in KINDS.items()}
    for v in p.decisions:
        lb = -GRB.INFINITY if v.lb is None else v.lb
        ub = GRB.INFINITY if v.ub is None else v.ub
        m.addVar(lb, ub, vtype=letters[v.kind], name=v.name)
    for d in p.definitions:
        m._m.made[len(m._m.made), d.variable] = d
        m._m.names.add(d.variable)
    for r in p.constraints:
        m.addConstr(Relation(LinExpr(m._m, dict(r.terms), -r.rhs), r.op), r.name)
    quad = {}
    for q in p.quadratic:
        quad[q.a, q.b] = quad.get((q.a, q.b), 0.0) + q.c
    goal = LinExpr(m._m, dict(p.objective), p.offset, quad)
    m.setObjective(goal, GRB.MINIMIZE if p.sense == "min" else GRB.MAXIMIZE)
    return m


def read(file: str, env: Env | None = None) -> Model:
    """Read a model that was written as LP, MPS, JSON or formula text."""
    return _from_problem(read_problem(file))
