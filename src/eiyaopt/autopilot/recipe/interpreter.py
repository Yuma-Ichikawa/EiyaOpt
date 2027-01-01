"""A small part of Python, interpreted node by node.

Nothing is passed to exec, there is no way to reach files, modules or attributes, and time and
memory are bounded.
"""

from __future__ import annotations

import ast
import operator
import re
from dataclasses import dataclass
from time import perf_counter

from ...expressions import Expr, Relation, Var
from ..material import Row
from .kitchen import MAX_LENGTH, Kitchen, RecipeError, _Above, _Off
from .lint import closed

MAX_STEPS = 20_000_000


MAX_SECONDS = 30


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
            if isinstance(target, ast.Name) and isinstance(value, dict):
                # A table may be looked up in another way, as long as it comes from the table.
                read = {n.id for n in ast.walk(node.value) if isinstance(n, ast.Name)}
                if target.id in self.kitchen.values["tables"] and target.id in read:
                    scope[target.id] = value
                    continue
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
                    f"for row in {target.id}, and never type them again. Functions such as "
                    "clock and distance take it as it is"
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
        if op is ast.Pow and (isinstance(b, Expr) or abs(b) > 16):
            raise RecipeError("This power is not available")
        if op in (ast.Mod, ast.FloorDiv) and isinstance(a, Expr):
            raise RecipeError("Decisions cannot be rounded")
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
            if node.attr in {"ceil", "floor", "sqrt", "exp", "log"}:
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
