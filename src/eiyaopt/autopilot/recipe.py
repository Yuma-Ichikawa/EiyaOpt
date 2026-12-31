"""Run a model that an assistant wrote, without trusting it.

A recipe is a small part of Python: assignments, loops, comprehensions, arithmetic and the
functions below. It is interpreted here node by node. Nothing is passed to exec, there is no way
to reach files, modules or attributes, and time and memory are bounded. Every row of every table
is available, so the assistant writes rules and never copies data.
"""

from __future__ import annotations

import ast
import math
import operator
import re
from dataclasses import dataclass, field
from itertools import product
from time import perf_counter

from ..model import Expr, Model, Relation, Var, quicksum
from ..schema import Problem
from .documents import Row, Table

MAX_STEPS = 20_000_000
MAX_SECONDS = 30
MAX_LENGTH = 2_000_000
_FORMAT = re.compile(r"^[<>^+,]?0?\d{0,2},?(\.\d{1,2})?[dfg%s]?$")

_BINARY = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}  # fmt: skip
_COMPARE = {
    ast.Lt: operator.lt, ast.LtE: operator.le, ast.Gt: operator.gt, ast.GtE: operator.ge,
    ast.Eq: operator.eq, ast.NotEq: operator.ne, ast.Is: operator.is_, ast.IsNot: operator.is_not,
    ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b,
}  # fmt: skip
_METHODS = {
    dict: {"items", "keys", "values", "get", "setdefault"},
    str: {"lower", "upper", "strip", "split", "startswith", "endswith", "title"},
    list: {"append", "index", "count"},
    set: {"add"},
}


class RecipeError(ValueError):
    """A mistake in a recipe, with the line for the assistant that has to repair it."""


@dataclass
class Built:
    problem: Problem
    groups: list[dict] = field(default_factory=list)
    today: dict[str, float] = field(default_factory=dict)
    hollow: list[str] = field(default_factory=list)  # limits that can never be violated


@dataclass
class _Above:
    """amount > 0, which is no limit but a question: is there anything at all?"""

    amount: Expr


@dataclass
class _Off:
    """not choice"""

    choice: Var


class _Gone:
    """A name that was only set inside a loop. Outside it would hold the last value."""

    def __init__(self, line: int):
        self.line = line


class _Leave(Exception):
    pass


class _Skip(Exception):
    pass


@dataclass
class _Function:
    names: list[str]
    body: ast.expr
    scope: dict


class Kitchen:
    """The functions a recipe may call, bound to one model."""

    def __init__(self, title: str, tables: list[Table]):
        self.model = Model(title[:200] or "Plan")
        self.groups: dict[str, dict] = {}
        self.today: dict[str, float] = {}
        self.names: set[str] = set()
        self.decisions: dict[str, tuple] = {}
        self.line = 0
        self.links: list[tuple[int, Var, Expr, str]] = []
        self.conditions: list[tuple[int, Var, Relation, str, bool]] = []
        self.effect: dict[int, list] = {}  # per line: limits and whether they can bind
        self.values = {t.name: t.records() for t in tables}
        self.columns = {id(self.values[t.name]): t.columns for t in tables}
        self.values |= {"inf": math.inf, "pi": math.pi, "tables": dict(self.values)}
        self.functions = {
            "number": self.number, "integer": self.integer, "choice": self.choice, "used": self.used,
            "total": self.total, "sum": self.total, "limit": self.limit, "when": self.when,
            "largest": self.largest, "smallest": self.smallest, "absolute": self.absolute,
            "maximize": self.maximize, "minimize": self.minimize, "today": self.now,
            "columns": self.heads, "len": len, "abs": self.size, "round": round, "int": int,
            "float": float, "str": self.text, "bool": bool, "min": self.least, "max": self.most,
            "range": self.count, "list": list, "set": set, "dict": dict, "tuple": tuple,
            "sorted": sorted, "reversed": lambda x: list(reversed(x)), "enumerate": enumerate,
            "zip": zip, "any": any, "all": all, "ceil": math.ceil, "floor": math.floor,
            "sqrt": math.sqrt, "product": self.pairs, "next": self.first,
        }  # fmt: skip

    # Decisions

    def _decide(self, kind, what, keys, low, high):
        if not isinstance(what, str) or not what.strip():
            raise TypeError("The first argument of a decision is its name in quotes")
        what = what.strip()
        keys = [str(k) for k in keys]
        name = f"{what}[{','.join(keys)}]" if keys else what
        for side in (low, high):
            if isinstance(side, Expr):
                raise TypeError(f"{name}: min and max must be numbers. Use limit(...) instead")
        if high is not None and math.isinf(high):
            high = None
        if low is None or math.isinf(low):
            low = None
        if kind == "integer":
            low = None if low is None else math.ceil(low - 1e-9)
            high = None if high is None else math.floor(high + 1e-9)
        if name in self.decisions:
            # Asking for the same decision again is a common way to refer to it.
            old_kind, v = self.decisions[name]
            if old_kind != kind:
                raise ValueError(f"The decision {name} already exists with another type")
            return v
        v = self.model.var(name, kind, lb=low, ub=high)
        self.decisions[name] = kind, v
        group = self.groups.setdefault(
            what, {"name": what, "kind": kind, "keys": [], "names": []}
        )
        group["keys"].append(keys)
        group["names"].append(name)
        return v

    def number(self, what, *keys, min=0, max=None):
        return self._decide("continuous", what, keys, min, max)

    def integer(self, what, *keys, min=0, max=None):
        return self._decide("integer", what, keys, min, max)

    def choice(self, what, *keys):
        return self._decide("binary", what, keys, 0, 1)

    def used(self, what, *rest, amount=None):
        """A choice that is 1 as soon as an amount is above 0, as fixed costs need it."""
        keys = list(rest)
        if amount is None:
            amount = keys.pop() if keys else None
        if isinstance(amount, Relation) and amount.op == ">=":
            amount = _Above(amount.expr)  # "at least 1" asks the same question
        if not isinstance(amount, (Expr, _Above)):
            raise TypeError('Write used("what", key, amount) with an amount made of decisions')
        known = len(self.decisions)
        y = self.choice(what, *keys)
        if len(self.decisions) > known:
            self.tie(y, amount)
        return y

    def tie(self, y, amount):
        if isinstance(amount, _Above):
            amount = amount.amount
        if amount.quad or any(c < 0 for c in amount.terms.values()):
            raise ValueError("used(...) needs a plain sum of amounts")
        self.links.append((self.line, y, amount, self._label(f"{y.name} if used")))

    def connect(self):
        """Write used(...) and when(...) as limits, with bounds that the other limits imply."""
        if not self.links and not self.conditions:
            return
        variables = self.model._vars
        top = {k: math.inf if v.ub is None else v.ub for k, v in variables.items()}
        rows = [
            r for r in self.model._rows.values()
            if r.op != ">=" and all(
                c > 0 and variables[k].lb is not None and variables[k].lb >= 0
                for k, c in r.terms.items()
            )
        ]  # fmt: skip
        for r in rows:
            for k, c in r.terms.items():
                top[k] = min(top[k], r.rhs / c)
        for line, y, relation, label, off in self.conditions:
            terms = relation.expr.terms
            if (
                off
                and relation.op == "<="
                and relation.expr.constant == 0
                and all(c > 0 for c in terms.values())
            ):
                self.links.append((line, y, relation.expr, label))  # nothing unless chosen
                continue
            for k in terms:
                if variables[k].ub is None and math.isfinite(top[k]):
                    variables[k] = variables[k].model_copy(update={"ub": top[k]})
            try:
                self.model.indicator(y, relation, label, active=not off)
            except (ValueError, TypeError) as exc:
                raise RecipeError(f"Line {line}: {exc}") from None
        for line, y, amount, label in self.links:
            most = sum(c * top[k] for k, c in amount.terms.items())
            for r in rows:  # a capacity on the same sum gives the best bound
                if all(r.terms.get(k, 0) >= c for k, c in amount.terms.items()):
                    most = min(most, r.rhs)
            if math.isinf(most):
                raise RecipeError(
                    f"Line {line}: This needs a limit on the amount. Give the decisions a "
                    "max, or add the limit on the capacity"
                )
            self.model.add(amount - amount.constant <= max(0.0, most) * y, label)

    # Expressions

    @staticmethod
    def total(items, start=0):
        items = list(items)
        for x in items:
            if x is None:
                raise TypeError("total() met an empty cell")
            if isinstance(x, (Relation, _Above)):
                raise TypeError("total() adds amounts, not comparisons")
        if any(isinstance(x, Expr) for x in items):
            return quicksum([start, *items])
        return (
            math.fsum(items) + start
            if any(isinstance(x, float) for x in items)
            else sum(items, start)
        )

    def largest(self, items):
        return self.model.max_of(list(items))

    def smallest(self, items):
        return self.model.min_of(list(items))

    def absolute(self, x):
        return self.model.abs_of(x) if isinstance(x, Expr) else abs(x)

    def size(self, x):
        return self.absolute(x)

    def _pick(self, choose, linear, items, options):
        items = list(items[0]) if len(items) == 1 else list(items)
        if any(isinstance(x, Expr) for x in items):
            raise TypeError(f"Use {linear}([...]) when decisions are involved")
        return choose(items, **options)

    def least(self, *items, **options):
        return self._pick(min, "smallest", items, options)

    def most(self, *items, **options):
        return self._pick(max, "largest", items, options)

    # Limits and the goal

    def _label(self, name):
        name = " ".join(str(name).split())[:200] or "limit"
        base, k = name, 2
        while name in self.names:
            name, k = f"{base} ({k})", k + 1
        self.names.add(name)
        return name

    def limit(self, name, relation):
        if isinstance(name, Relation) and isinstance(relation, str):
            name, relation = relation, name
        if isinstance(relation, _Above):
            raise TypeError(f"The limit {name!r} needs a smallest amount, such as >= 1")
        if relation is True:
            return
        if relation is False:
            raise ValueError(f"The limit {name!r} contains no decision and can never hold")
        if not isinstance(relation, Relation):
            raise TypeError(f"The limit {name!r} needs a comparison such as a <= b")
        if not relation.expr.terms and not relation.expr.quad:
            x = relation.expr.constant
            held = {"<=": x <= 1e-9, ">=": x >= -1e-9, "==": abs(x) <= 1e-9}[relation.op]
            if held:  # both sides cancel out, so the rule says nothing
                self.effect.setdefault(self.line, []).append((str(name), True))
            return self.limit(name, held)
        label = self._label(name)
        self.model.add(relation, label)
        low, high = self.model.bounds(relation.expr)
        room = 1e-9 * (1 + abs(relation.expr.constant))
        loose = {"<=": high <= room, ">=": low >= -room, "==": low == high}[relation.op]
        self.effect.setdefault(self.line, []).append((label, loose))

    def when(self, switch, relation, name="condition"):
        off = isinstance(switch, _Off)
        y = switch.choice if off else switch
        if not isinstance(y, Var):
            raise TypeError("Write when(yes_or_no_decision, left <= right)")
        v = self.model._vars[y.name]
        if v.kind == "integer" and v.lb == 0 and v.ub == 1:
            self.model._vars[y.name] = v.model_copy(update={"kind": "binary"})
        if relation is True:
            return
        if relation is False:  # what can never hold rules this case out
            self.model.add(1 * y >= 1 if off else 1 * y <= 0, self._label(name))
            return
        if isinstance(relation, _Above):
            terms = relation.amount.terms
            if any(
                self.model._vars[k].kind == "continuous" or c != int(c) for k, c in terms.items()
            ):
                raise TypeError("when(..., amount > 0) needs a smallest amount, such as >= 1")
            relation = relation.amount >= 1
        if not isinstance(relation, Relation):
            raise TypeError("Write when(yes_or_no_decision, left <= right)")
        self.conditions.append((self.line, y, relation, self._label(name), off))

    def maximize(self, x):
        self._aim(x, self.model.maximize, self.model.minimize)

    def minimize(self, x):
        self._aim(x, self.model.minimize, self.model.maximize)

    @staticmethod
    def _aim(x, wanted, opposite):
        """The largest negative cost is the lowest cost. People expect to read the latter."""
        x = quicksum([x])
        values = [*x.terms.values(), *x.quad.values()]
        if values and x.constant <= 0 and all(c < 0 for c in values):
            opposite(-x)
        else:
            wanted(x)

    def now(self, decision, amount):
        if not isinstance(decision, Var):
            raise TypeError("today(decision, amount) needs one decision")
        self.today[decision.name] = float(amount or 0)

    # Data

    def heads(self, table):
        known = self.columns.get(id(table))
        if known is None:
            raise TypeError("columns() needs one of the tables")
        return list(known)

    @staticmethod
    def first(items, *default):
        return next(iter(items), *default) if default else next(iter(items))

    @staticmethod
    def count(*limits):
        out = range(*limits)
        if len(out) > MAX_LENGTH:
            raise ValueError("The range is too long")
        return out

    @staticmethod
    def pairs(*lists):
        lists = [list(x) for x in lists]
        if math.prod(map(len, lists)) > MAX_LENGTH:
            raise ValueError("product() would be too long")
        return list(product(*lists))

    @staticmethod
    def text(x=""):
        if isinstance(x, (Expr, Relation, _Above)):
            raise TypeError("A decision has no text")
        if isinstance(x, (list, dict, set, tuple)):
            raise TypeError("Only single values can be turned into text")
        return str(x)


class Cook:
    """The interpreter."""

    def __init__(self, kitchen: Kitchen):
        self.kitchen = kitchen
        self.steps = 0
        self.end = perf_counter() + MAX_SECONDS
        self.line = 0
        self.empty = "A cell"
        self.callable = {id(f) for f in kitchen.functions.values()}

    def spend(self, cost=1):
        self.steps += cost
        if self.steps > MAX_STEPS or (self.steps & 4095 < cost and perf_counter() > self.end):
            raise RecipeError("The recipe takes too long. Use fewer nested loops")

    def run(self, code: str):
        try:
            tree = ast.parse(closed(code))
        except (SyntaxError, ValueError, RecursionError, MemoryError) as exc:
            line = getattr(exc, "lineno", None) or 0
            text = (code.splitlines()[line - 1 : line] or [""])[0].strip()[:120]
            hint = getattr(exc, "msg", str(exc))
            if "must be parenthesized" in hint:
                hint = "One limit(...) holds one comparison. Put it inside a for loop"
            raise RecipeError(f"Line {line}: {hint}: {text}") from None
        scope = {**self.kitchen.functions, **self.kitchen.values}
        lines = code.splitlines()

        def fail(text):
            shown = lines[self.line - 1].strip()[:160] if 0 < self.line <= len(lines) else ""
            return RecipeError(f"Line {self.line}: {text}\n    {shown}".rstrip())

        try:
            self.block(tree.body, scope)
        except RecipeError as exc:
            raise fail(exc) from None
        except (_Leave, _Skip):
            raise fail("break or continue outside of a loop") from None
        except KeyError as exc:
            text = exc.args[0] if exc.args else ""
            told = isinstance(text, str) and " " in text
            raise fail(text if told else f"The key {text!r} is missing") from None
        except StopIteration:
            raise fail("next() found nothing") from None
        except (TypeError, ValueError, ArithmeticError, LookupError, AttributeError) as exc:
            raise fail(exc) from None
        except (RecursionError, MemoryError):
            raise fail("The recipe is nested too deeply") from None

    # Statements

    def block(self, body, scope):
        for node in body:
            self.line = self.kitchen.line = getattr(node, "lineno", self.line)
            self.spend()
            method = getattr(self, "do_" + type(node).__name__, None)
            if method is None:
                raise RecipeError(
                    f"{type(node).__name__} is not available. Use assignments, for, if and the "
                    "listed functions"
                )
            method(node, scope)

    def do_Expr(self, node, scope):
        self.eval(node.value, scope)

    def do_Pass(self, node, scope):
        pass

    def do_Import(self, node, scope):
        if any(a.name != "math" for a in node.names):
            raise RecipeError("Imports are not available. Everything needed is already there")

    def do_Assign(self, node, scope):
        value = self.eval(node.value, scope)
        for target in node.targets:
            self.bind(target, value, scope)

    def do_AnnAssign(self, node, scope):
        if node.value is not None:
            self.bind(node.target, self.eval(node.value, scope), scope)

    def do_AugAssign(self, node, scope):
        old = self.eval(ast.copy_location(self.load(node.target), node), scope)
        value = self.combine(type(node.op), old, self.eval(node.value, scope))
        self.bind(node.target, value, scope)

    def do_If(self, node, scope):
        self.block(node.body if self.truth(node.test, scope) else node.orelse, scope)

    def do_For(self, node, scope):
        before = set(scope)
        self.loop_body(node, scope)
        for name in set(scope) - before:
            scope[name] = _Gone(node.lineno)

    def loop_body(self, node, scope):
        for item in self.each(self.eval(node.iter, scope)):
            self.bind(node.target, item, scope)
            try:
                self.block(node.body, scope)
            except _Skip:
                continue
            except _Leave:
                return
        self.block(node.orelse, scope)

    def do_Break(self, node, scope):
        raise _Leave

    def do_Continue(self, node, scope):
        raise _Skip

    @staticmethod
    def load(target):
        if isinstance(target, ast.Name):
            return ast.Name(target.id, ast.Load())
        if isinstance(target, ast.Subscript):
            return ast.Subscript(target.value, target.slice, ast.Load())
        raise RecipeError("This target cannot be assigned")

    def bind(self, target, value, scope):
        if isinstance(target, ast.Name):
            own = isinstance(value, list) and all(isinstance(x, Row) for x in value)
            if target.id in self.kitchen.values["tables"] and not own:
                raise RecipeError(
                    f"{target.id} is a table and already holds all of its rows. Read them with "
                    f"for row in {target.id}, and never type them again"
                )
            scope[target.id] = value
        elif isinstance(target, (ast.Tuple, ast.List)):
            values = list(self.each(value))
            if any(isinstance(t, ast.Starred) for t in target.elts) or len(values) != len(
                target.elts
            ):
                raise RecipeError(f"{len(values)} values for {len(target.elts)} names")
            for t, v in zip(target.elts, values, strict=True):
                self.bind(t, v, scope)
        elif isinstance(target, ast.Subscript):
            owner = self.eval(target.value, scope)
            if type(owner) not in (dict, list):
                raise RecipeError("Only your own lists and dictionaries can be changed")
            owner[self.eval(target.slice, scope)] = value
        else:
            raise RecipeError("This target cannot be assigned")

    # Expressions

    def eval(self, node, scope):
        self.spend()
        method = getattr(self, "on_" + type(node).__name__, None)
        if method is None:
            raise RecipeError(f"{type(node).__name__} is not available in a recipe")
        return method(node, scope)

    def truth(self, node, scope) -> bool:
        value = self.eval(node, scope)
        if isinstance(value, (Expr, Relation, _Above)):
            raise RecipeError(
                "A decision is not known yet, so it cannot be used in a condition. "
                "Use choice(...) and when(...)"
            )
        return bool(value)

    def each(self, value):
        if isinstance(value, (Expr, Relation, _Function)) or not hasattr(value, "__iter__"):
            raise RecipeError(f"Cannot loop over {type(value).__name__}")
        for item in value:
            self.spend()
            yield item

    def on_Constant(self, node, scope):
        if isinstance(node.value, (bytes, complex)) or node.value is ...:
            raise RecipeError("This kind of value is not available")
        if isinstance(node.value, int) and node.value.bit_length() > 1024:
            raise RecipeError("The number is too large")
        return node.value

    def on_Name(self, node, scope):
        try:
            value = scope[node.id]
            if isinstance(value, _Gone):
                raise RecipeError(
                    f"{node.id} was set in the loop at line {value.line} and has only its last "
                    "value here. Calculate it inside total(...) for every row"
                )
            return value
        except KeyError:
            tables = ", ".join(t for t in self.kitchen.values["tables"]) or "none"
            raise RecipeError(f"{node.id} is not defined. Tables: {tables}") from None

    def on_JoinedStr(self, node, scope):
        out = []
        for part in node.values:
            if isinstance(part, ast.Constant):
                out.append(part.value)
                continue
            form = self.on_JoinedStr(part.format_spec, scope) if part.format_spec else ""
            if not _FORMAT.match(form):
                raise RecipeError(f"The format {form!r} is not available")
            out.append(
                format(
                    self.kitchen.text(self.eval(part.value, scope))
                    if not form
                    else self.eval(part.value, scope),
                    form,
                )
            )
        return self.check("".join(out))

    def on_List(self, node, scope):
        return [self.eval(x, scope) for x in node.elts]

    def on_Tuple(self, node, scope):
        return tuple(self.eval(x, scope) for x in node.elts)

    def on_Set(self, node, scope):
        return {self.eval(x, scope) for x in node.elts}

    def on_Dict(self, node, scope):
        if any(k is None for k in node.keys):
            raise RecipeError("** is not available")
        return {
            self.eval(k, scope): self.eval(v, scope)
            for k, v in zip(node.keys, node.values, strict=True)
        }

    def loop(self, generators, scope, out):
        if not generators:
            out(scope)
            return
        first, rest = generators[0], generators[1:]
        for item in self.each(self.eval(first.iter, scope)):
            self.bind(first.target, item, scope)
            if all(self.truth(q, scope) for q in first.ifs):
                self.loop(rest, scope, out)

    def crossed(self, node):
        """Two loops over one table pair every row with every other row, rarely on purpose."""
        seen = set()
        for g in node.generators:
            name = getattr(g.iter, "id", None)
            if name in seen and not g.ifs and name in self.kitchen.values["tables"]:
                raise RecipeError(
                    f"Two loops over {name} combine every row with every other row. Take all "
                    "values from one row, in one loop"
                )
            seen.add(name)

    def on_ListComp(self, node, scope):
        self.crossed(node)
        out = []
        self.loop(node.generators, dict(scope), lambda s: out.append(self.eval(node.elt, s)))
        return out

    on_GeneratorExp = on_ListComp

    def on_SetComp(self, node, scope):
        return set(self.on_ListComp(node, scope))

    def on_DictComp(self, node, scope):
        out = {}

        def put(s):
            out[self.eval(node.key, s)] = self.eval(node.value, s)

        self.loop(node.generators, dict(scope), put)
        return out

    def on_BinOp(self, node, scope):
        return self.combine(
            type(node.op), self.eval(node.left, scope), self.eval(node.right, scope)
        )

    def combine(self, op, a, b):
        if op not in _BINARY:
            raise RecipeError("This operator is not available")
        for x in (a, b):
            if x is None:
                raise RecipeError(
                    f"{self.empty} is empty. Skip empty cells: add `if row[...] is not None`, and "
                    "create no decision for them"
                )
            if isinstance(x, Expr):
                self.spend(1 + len(x.terms) // 4)
        numeric = all(isinstance(x, (int, float, Expr)) for x in (a, b))
        if not numeric:
            joined = op is ast.Add and type(a) is type(b) and type(a) in (str, list, tuple)
            minus = op is ast.Sub and isinstance(a, set) and isinstance(b, set)
            if not joined and not minus:
                kinds = f"{type(a).__name__} and {type(b).__name__}"
                raise RecipeError(
                    f"Cannot calculate with {kinds}: {str(a)[:40]!r}, {str(b)[:40]!r}"
                )
            self.spend(len(a) + len(b))
            return self.check(_BINARY[op](a, b))
        if op is ast.Pow and (isinstance(b, Expr) or abs(b) > 64):
            raise RecipeError("This power is not available")
        if op in (ast.Mod, ast.FloorDiv) and isinstance(a, Expr):
            raise RecipeError("Decisions cannot be rounded")
        if isinstance(b, Expr) and op is ast.Div:
            raise RecipeError("Dividing by a decision is not linear")
        return self.check(_BINARY[op](a, b))

    @staticmethod
    def check(value):
        if isinstance(value, int) and value.bit_length() > 1024:
            raise RecipeError("The number is too large")
        if isinstance(value, (str, list, tuple)) and len(value) > MAX_LENGTH:
            raise RecipeError("The value is too long")
        return value

    def on_UnaryOp(self, node, scope):
        value = self.eval(node.operand, scope)
        if isinstance(node.op, ast.Not):
            if isinstance(value, Var):
                return _Off(value)
            if isinstance(value, (Expr, Relation, _Above)):
                raise RecipeError("not works on a single choice only")
            return not value
        if not isinstance(value, (int, float, Expr)) or isinstance(node.op, ast.Invert):
            raise RecipeError("A sign needs a number")
        return -value if isinstance(node.op, ast.USub) else value

    def on_BoolOp(self, node, scope):
        stop = isinstance(node.op, ast.Or)
        value = None
        for part in node.values:
            value = self.eval(part, scope)
            if isinstance(value, (Expr, Relation, _Above)):
                raise RecipeError("Use two limits instead of and/or with decisions")
            if bool(value) is stop:
                break
        return value

    def on_IfExp(self, node, scope):
        return self.eval(node.body if self.truth(node.test, scope) else node.orelse, scope)

    def on_Compare(self, node, scope):
        left, result = self.eval(node.left, scope), True
        for op, right in zip(node.ops, node.comparators, strict=True):
            right = self.eval(right, scope)
            if type(op) in (ast.In, ast.NotIn) and isinstance(right, (list, tuple, str)):
                self.spend(1 + len(right) // 16)
            if isinstance(left, Expr) or isinstance(right, Expr):
                if len(node.ops) > 1:
                    raise RecipeError("Write a <= x <= b as two limits")
                if (
                    type(op) is ast.Gt
                    and right == 0
                    and not isinstance(right, Expr)
                    and len(node.ops) == 1
                ):
                    return _Above(left)
                if type(op) in (ast.Lt, ast.Gt):
                    raise RecipeError("Use <= or >= with decisions, not < or >")
                if (
                    left is None
                    or right is None
                    or isinstance(left, str)
                    or isinstance(right, str)
                ):
                    raise RecipeError(
                        f"A decision is compared with {right if isinstance(left, Expr) else left!r}"
                    )
            result = _COMPARE[type(op)](left, right)
            if isinstance(result, (Relation, _Above)):
                return result
            if not result:
                return False
            left = right
        return result

    def on_Subscript(self, node, scope):
        owner = self.eval(node.value, scope)
        if isinstance(node.slice, ast.Slice):
            parts = [
                self.eval(x, scope) if x else None
                for x in (node.slice.lower, node.slice.upper, node.slice.step)
            ]
            if not isinstance(owner, (str, list, tuple)):
                raise RecipeError("Only lists and text can be sliced")
            return owner[slice(*parts)]
        if not isinstance(owner, (dict, list, tuple, str, range)):
            raise RecipeError(f"{type(owner).__name__} has no entries")
        key = self.eval(node.slice, scope)
        if isinstance(owner, list) and isinstance(key, str):
            raise RecipeError(
                f"This is a list of rows. Loop over it: for row in ...: row[{key!r}]"
            )
        if isinstance(owner, dict) and isinstance(key, tuple) and key not in owner:
            name = ast.unparse(node.value)
            raise RecipeError(
                f"{name}{list(key)} was never created. Create it for every combination, or skip "
                f"what is missing: add `if (...) in {name}`"
            )
        value = owner[key]
        if value is None and isinstance(owner, Row):
            self.empty = f"The cell {key!r} in row {owner.number} of {owner.table}"
        return value

    def on_Lambda(self, node, scope):
        a = node.args
        if a.defaults or a.kwonlyargs or a.vararg or a.kwarg or a.posonlyargs:
            raise RecipeError("This lambda is not available")
        return _Function([x.arg for x in a.args], node.body, scope)

    def on_Attribute(self, node, scope):
        if isinstance(node.value, ast.Name) and node.value.id == "math":
            if node.attr in {"ceil", "floor", "sqrt"}:
                return self.kitchen.functions[node.attr]
            if node.attr in {"inf", "pi"}:
                return self.kitchen.values[node.attr]
        raise RecipeError(f".{node.attr} is not available")

    def on_Call(self, node, scope):
        options = {}
        for k in node.keywords:
            if k.arg is None:
                raise RecipeError("** is not available")
            options[k.arg] = self.eval(k.value, scope)
        arguments = []
        for a in node.args:
            if isinstance(a, ast.Starred):
                arguments.extend(self.each(self.eval(a.value, scope)))
            else:
                arguments.append(self.eval(a, scope))
        if "key" in options:
            options["key"] = self.function(options["key"])
        for a in arguments:
            if isinstance(a, (list, tuple, dict, set)):
                self.spend(1 + len(a) // 8)
        if isinstance(node.func, ast.Attribute):
            math_call = isinstance(node.func.value, ast.Name) and node.func.value.id == "math"
            if not math_call:
                owner = self.eval(node.func.value, scope)
                for kind, names in _METHODS.items():
                    if isinstance(owner, Row) and node.func.attr == "setdefault":
                        raise RecipeError("The tables cannot be changed")
                    if isinstance(owner, kind) and node.func.attr in names:
                        out = getattr(kind, node.func.attr)(owner, *arguments, **options)
                        views = node.func.attr in ("items", "keys", "values")
                        return list(out) if views else out
                if isinstance(owner, str) and node.func.attr in {"replace", "join"}:
                    return self.words(node.func.attr, owner, arguments)
                raise RecipeError(f".{node.func.attr}() is not available")
        f = self.eval(node.func, scope)
        if isinstance(f, _Function):
            return self.function(f)(*arguments)
        if id(f) not in self.callable:
            raise RecipeError(f"{ast.unparse(node.func)} is not a function")
        out = f(*arguments, **options)
        return list(out) if isinstance(out, (zip, enumerate)) else out

    def words(self, method, owner, arguments):
        if method == "join":
            parts = [self.kitchen.text(x) for x in self.each(arguments[0])]
            if sum(map(len, parts)) + len(owner) * len(parts) > MAX_LENGTH:
                raise RecipeError("The text is too long")
            return owner.join(parts)
        old, new = arguments
        if (len(owner) + 1) * (len(new) + 1) > MAX_LENGTH:
            raise RecipeError("The text is too long")
        return owner.replace(old, new)

    def function(self, f):
        if not isinstance(f, _Function):
            if id(f) in self.callable:
                return f
            raise RecipeError("key needs a lambda")

        def call(*values):
            if len(values) != len(f.names):
                raise RecipeError("The lambda has a different number of arguments")
            return self.eval(f.body, {**f.scope, **dict(zip(f.names, values, strict=True))})

        return call


def build(code: str, tables: list[Table], title: str = "Plan") -> Built:
    """Run a recipe on tables and return the model."""
    kitchen = Kitchen(title, tables)
    Cook(kitchen).run(code)
    if not kitchen.groups:
        raise RecipeError("The recipe creates no decision. Use number, integer or choice")
    kitchen.connect()
    try:
        problem = kitchen.model.problem()
    except ValueError as exc:
        raise RecipeError(str(exc)) from None
    hollow = [rows[0][0] for rows in kitchen.effect.values() if all(x for _, x in rows)]
    return Built(problem, list(kitchen.groups.values()), kitchen.today, hollow)


def closed(code: str) -> str:
    """Add brackets that are missing at the end of a line. Small models lose count of them."""
    lines = code.splitlines()
    for _ in range(6):
        try:
            ast.parse("\n".join(lines))
            break
        except SyntaxError as exc:
            if re.match(r"unmatched '[)\]}]'", exc.msg or "") and exc.lineno and exc.offset:
                text = lines[exc.lineno - 1]
                lines[exc.lineno - 1] = text[: exc.offset - 1] + text[exc.offset :]
                continue
            found = re.match(r"'([(\[{])' was never closed", exc.msg or "")
            if not found or not exc.lineno:
                return code
            i = exc.lineno - 1
            # The statement ends where the next one begins.
            while (
                i + 1 < len(lines)
                and lines[i + 1][:1] in (" ", ")", "]", "}")
                and lines[i].rstrip().endswith((",", "(", "[", "{", "+"))
            ):
                i += 1
            text, mark, note = (
                lines[i].partition("  #") if "  #" in lines[i] else (lines[i], "", "")
            )
            lines[i] = text.rstrip() + {"(": ")", "[": "]", "{": "}"}[found[1]] + mark + note
        except (ValueError, RecursionError, MemoryError):
            return code
    else:
        return code
    return "\n".join(lines)


_COMMON = {0, 1, 2, 7, 10, 12, 24, 30, 52, 60, 100, 365, 1000, 1440, 3600}


def unfounded(code: str, sources: str, tables: list[Table]) -> list[str]:
    """Numbers in a recipe that appear nowhere in the material."""
    known = set(_COMMON)
    for x in re.findall(r"\d[\d,]*\.?\d*", sources):
        try:
            v = float(x.replace(",", "").rstrip("."))
        except ValueError:
            continue
        # Units are often converted: kg to g, hours to minutes, 万円 to 円.
        known |= {v, v / 100, v / 1000, v / 60, v * 60, v * 100, v * 1000, v * 10_000}
    for t in tables:
        for r in t.rows:
            known |= {x for x in r if isinstance(x, (int, float))}
    close = {round(float(v), 9) for v in known}
    out = []
    for node in ast.walk(ast.parse(closed(code))):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            v = round(abs(float(node.value)), 9)
            text = f"{node.value:g}"
            if v not in close and text not in out:
                out.append(text)
    return out


def idle(code: str, tables: list[Table]) -> tuple[list[str], list[str]]:
    """Tables that a recipe never touches, and columns that play no part."""
    names, words, looped, dynamic = set(), set(), set(), False
    for node in ast.walk(ast.parse(closed(code))):
        if isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            words.add(node.value)
        elif isinstance(node, ast.Subscript):
            dynamic |= not isinstance(node.slice, (ast.Constant, ast.Tuple, ast.Slice))
        elif isinstance(node, ast.Call) and getattr(node.func, "id", "") == "columns":
            looped |= {a.id for a in node.args if isinstance(a, ast.Name)}
    unused = [t.name for t in tables if t.name not in names]
    if dynamic:  # row[site] reaches the columns whose names are values of another table
        words |= {x for t in tables for r in t.rows for x in r if isinstance(x, str)}
    columns = [
        f"{t.name}: {c}"
        for t in tables
        if t.name in names and t.name not in looped
        for c in t.columns if c not in words
    ]  # fmt: skip
    return unused, columns


__all__ = ["Built", "RecipeError", "Row", "build", "idle", "unfounded"]
