"""Plain-text algebra that people type and language models write.

    # Weekly production
    max: 45 chair + 70 desk
    wood: 2 chair + 5 desk <= 100
    labor: 3 chair + 2 desk <= 90
    0 <= chair <= 40
    int chair, desk

Nonlinear functions work in the objective and in constraints: exp, log, sqrt, sin, cos, tan,
tanh, abs, max, min, products, quotients and powers, as in ``min: (x - y)^2 + 3 exp(-x) / y``.

Variables exist once they are mentioned and start at zero. A lone variable compared with a
number is a bound unless the line has a label. Unusual names go in backticks.
"""

from __future__ import annotations

import re

from . import functions
from .expressions import Definitions, Expr, quicksum
from .schema import Constraint, Problem, Product, Variable

_NAME = r"[^\W\d][\w・·]*(?:\[[^\]\n]*\])?"
_TOKEN = re.compile(
    rf"\s*(?:(?P<number>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)|`(?P<quoted>[^`\n]+)`"
    rf"|(?P<name>{_NAME})|(?P<op><=|>=|==|=|<|>|\*\*|[-+*/^(),:]))"
)
_SYMBOLS = str.maketrans(
    {
        "≤": "<=", "≦": "<=", "≥": ">=", "≧": ">=", "＝": "=", "＜": "<", "＞": ">",
        "＋": "+", "－": "-", "−": "-", "–": "-", "×": "*", "＊": "*", "⋅": "*", "÷": "/",
        "／": "/", "（": "(", "）": ")", "，": ",", "、": ",", "：": ":", "；": ";",
        "²": "^2", "　": " ", "．": ".", **{chr(0xFF10 + i): str(i) for i in range(10)},
    }
)  # fmt: skip
_GOALS = {
    "max": "max", "maximize": "max", "maximise": "max", "最大化": "max",
    "min": "min", "minimize": "min", "minimise": "min", "最小化": "min",
}  # fmt: skip
_KINDS = {
    "int": "integer", "integer": "integer", "general": "integer", "整数": "integer",
    "bin": "binary", "binary": "binary", "bool": "binary", "二値": "binary",
    "free": "free", "自由": "free",
}  # fmt: skip
_FUNCTIONS = {
    "exp": functions.exp, "log": functions.log, "ln": functions.log, "sqrt": functions.sqrt,
    "sin": functions.sin, "cos": functions.cos, "tan": functions.tan, "tanh": functions.tanh,
    "abs": functions.absolute, "max": functions.maximum, "min": functions.minimum,
}  # fmt: skip
_TITLES = {"name", "title", "名前", "モデル"}
_COMPARE = {"<=": "<=", "<": "<=", ">=": ">=", ">": ">=", "=": "==", "==": "=="}
_FLIP = {"<=": ">=", ">=": "<=", "==": "=="}


class _Line:
    def __init__(self, source: str, owner: Definitions):
        self.owner = owner
        self.tokens, at = [], 0
        while at < len(source):
            if not source[at:].strip():
                break
            match = _TOKEN.match(source, at)
            if not match:
                raise ValueError(f"cannot read “{source[at:].strip()[:12]}”")
            kind = match.lastgroup
            self.tokens.append(("name" if kind == "quoted" else kind, match[kind], kind))
            at = match.end()
        self.at = 0
        self.names: list[str] = []  # variables in the order in which they appear

    def peek(self, offset=0):
        i = self.at + offset
        return self.tokens[i][:2] if i < len(self.tokens) else (None, "")

    def next(self):
        token = self.peek()
        self.at += 1
        return token

    def accept(self, *symbols):
        if self.peek()[0] == "op" and self.peek()[1] in symbols:
            return self.next()[1]
        return None

    def word(self, table):
        """A keyword that was not written in backticks."""
        if self.at < len(self.tokens) and self.tokens[self.at][2] == "name":
            return table.get(self.peek()[1].lower())
        return None

    def calls_and_compares(self) -> bool:
        """max(x, y) <= 3 is a constraint, while max (x + y) is an objective."""
        call = self.peek(1) == ("op", "(")
        return call and any(t[1] in ("<=", ">=", "<", ">") for t in self.tokens if t[0] == "op")

    def expression(self) -> Expr:
        parts = [self.term()]
        while sign := self.accept("+", "-"):
            parts.append(self.term() if sign == "+" else -self.term())
        return quicksum(parts)

    def term(self) -> Expr:
        value = self.factor()
        while True:
            if self.accept("*"):
                value = value * self.factor()
            elif self.accept("/"):
                divisor = self.factor()
                if not divisor.is_number:
                    value = value / divisor
                elif divisor.constant:
                    value = value / divisor.constant
                else:
                    raise ValueError("you cannot divide by 0")
            elif self.peek()[0] in ("name", "number") or self.peek() == ("op", "("):
                value = value * self.factor()  # 45 x means 45 * x
            else:
                return value

    def factor(self) -> Expr:
        if self.accept("-"):
            return -self.factor()
        if self.accept("+"):
            return self.factor()
        base = self.atom()
        if self.accept("^", "**"):
            sign = -1 if self.accept("-") else 1
            power = self.atom() * sign
            base = base ** (power.constant if power.is_number else power)
        return base

    def atom(self) -> Expr:
        call = self.word(_FUNCTIONS) if self.peek(1) == ("op", "(") else None
        kind, value = self.next()
        if kind == "number":
            return Expr(self.owner, {}, float(value))
        if call:
            return self.call(value, call)
        if kind == "name":
            self.names.append(value)
            return Expr(self.owner, {value: 1.0})
        if (kind, value) == ("op", "("):
            return self.closed(self.expression())
        raise ValueError(
            "the expression is incomplete" if kind is None else f"unexpected “{value}”"
        )

    def closed(self, value):
        if not self.accept(")"):
            raise ValueError("a parenthesis is not closed")
        return value

    def call(self, name: str, function) -> Expr:
        self.next()  # the parenthesis
        arguments = [self.expression()]
        while self.accept(","):
            arguments.append(self.expression())
        self.closed(None)
        several = name.lower() in ("max", "min")
        if len(arguments) > 1 and not several:
            raise ValueError(f"{name} takes one argument")
        plain = [x.constant if x.is_number else x for x in arguments]
        try:
            value = function(*plain) if len(plain) > 1 or not several else plain[0]
        except (ValueError, OverflowError):
            raise ValueError(f"{name} is not defined for this number") from None
        return value if isinstance(value, Expr) else Expr(self.owner, {}, value)


def _statements(text: str):
    """Join continued lines and yield (line number, statement, first comment)."""
    pending, start = "", 0
    for number, raw in enumerate(text.translate(_SYMBOLS).splitlines(), 1):
        for chunk in _uncomment(raw).split(";"):
            chunk = chunk.strip()
            if not chunk:
                continue
            joins = pending and (
                re.search(r"[-+*/(,:=<>]$", pending) or re.match(r"[+*/)=<>]", chunk)
            )
            if joins:
                pending += " " + chunk
            else:
                if pending:
                    yield start, pending
                pending, start = chunk, number
    if pending:
        yield start, pending


def _uncomment(line: str) -> str:
    quoted = False
    for i, ch in enumerate(line):
        if ch == "`":
            quoted = not quoted
        elif not quoted and (ch == "#" or line.startswith("//", i)):
            return line[:i]
    return line


def parse(text: str, name: str | None = None) -> Problem:
    """Read the text format. Errors name the line in question."""
    if len(text) > 20_000_000:
        raise ValueError("The input is too large")
    order: dict[str, dict] = {}
    rows, goal, sense = [], None, None
    used_rows = set()
    made = Definitions()

    def touch(*names):
        for k in names:
            order.setdefault(k, {"kind": "continuous", "lb": 0.0, "ub": None})

    def bound(k, op, value):
        touch(k)
        if op != "<=":
            order[k]["lb"] = value
        if op != ">=":
            order[k]["ub"] = value

    first = re.match(r"\s*(?:#|//)\s*(\S.*?)\s*(?:\n|$)", text)
    title = name or (first[1][:256] if first and first[1].isprintable() else None)
    for number, source in _statements(text):
        try:
            head = re.match(r"\s*([^\s:]+)\s*:\s*(\S.*)$", source)
            if head and head[1].lower() in _TITLES and not re.search(r"[<>=]", head[2]):
                title = head[2].strip()
                continue
            line = _Line(source, made)
            direction = None if line.calls_and_compares() else line.word(_GOALS)
            if direction and line.peek(1)[1] not in ("+", "-", "*", "<=", ">=", "=", "<", ">"):
                line.next()
                line.accept(":")
                if goal is not None:
                    raise ValueError("there are two objectives")
                goal, sense = line.expression(), direction
                if line.accept("="):  # max: profit = 3 x + 2 y
                    goal = line.expression()
                if line.peek()[0]:
                    raise ValueError(f"unexpected “{line.peek()[1]}”")
                touch(*line.names)
                continue
            kind = line.word(_KINDS)
            if kind and not any(t[1] in _COMPARE for t in line.tokens if t[0] == "op"):
                line.next()
                line.accept(":")
                while line.peek()[0]:
                    token, k = line.next()
                    if token != "name":
                        raise ValueError(f"expected a variable name, found “{k}”")
                    touch(k)
                    if kind == "free":
                        order[k]["lb"] = None
                    else:
                        order[k]["kind"] = kind
                    line.accept(",")
                continue
            label = None
            if line.peek()[0] in ("name", "number") and line.peek(1) == ("op", ":"):
                label = line.next()[1]
                line.next()
            elif ":" in source:
                head, _, rest = source.partition(":")
                label, line = head.strip().strip("`"), _Line(rest, made)
            sides, ops = [line.expression()], []
            while op := line.accept(*_COMPARE):
                ops.append(_COMPARE[op])
                sides.append(line.expression())
            if line.peek()[0]:
                raise ValueError(f"unexpected “{line.peek()[1]}”")
            touch(*line.names)
            if not ops:
                raise ValueError("a constraint needs <=, >= or =")
            for i, op in enumerate(ops):
                left, right = sides[i], sides[i + 1]
                left, right = made.lower(left), made.lower(right)
                if not left.terms and right.terms:
                    left, right, op = right, left, _FLIP[op]
                lone = len(left.terms) == 1 and not right.terms and not left.constant
                lone = lone and next(iter(left.terms)) in order
                if label is None and lone and next(iter(left.terms.values())) == 1:
                    bound(next(iter(left.terms)), op, right.constant)
                    continue
                expr = left - right
                key = label or f"c{len(rows) + 1}"
                if len(ops) > 1 and label:
                    key = f"{label}#{i + 1}"
                while key in used_rows:
                    if label:
                        raise ValueError(f"duplicate constraint name {key}")
                    key += "'"
                used_rows.add(key)
                rows.append(
                    Constraint(name=key, terms=expr.terms, op=op, rhs=0.0 - expr.constant)
                )
        except (ValueError, TypeError) as exc:
            message = exc.errors()[0]["msg"] if hasattr(exc, "errors") else str(exc)
            raise ValueError(f"Line {number}: {message}") from None
    if goal is None:
        raise ValueError("Write an objective line that starts with “max:” or “min:”")
    if not order:
        raise ValueError("The model has no variables")
    variables = []
    for k, v in order.items():
        if v["kind"] == "binary":
            v["lb"], v["ub"] = max(0.0, v["lb"] or 0.0), 1.0 if v["ub"] is None else v["ub"]
        variables.append(Variable(name=k, **v))
    goal = made.finish(goal)
    variables += made.variables()
    return Problem(
        name=title or "EiyaOpt",
        sense=sense,
        variables=variables,
        objective=goal.terms,
        quadratic=[Product(a=a, b=b, c=c) for (a, b), c in goal.quad.items()],
        offset=goal.constant,
        constraints=rows,
        definitions=list(made.made.values()),
    )


def number(x: float) -> str:
    return str(int(x)) if float(x).is_integer() and abs(x) < 1e15 else repr(float(x))


def _quote(k: str) -> str:
    plain = re.fullmatch(_NAME, k) and k.lower() not in {*_GOALS, *_KINDS, *_TITLES, *_FUNCTIONS}
    return k if plain and k == k.translate(_SYMBOLS) else f"`{k}`"


class _Writer:
    """Writes sums, with functions in place of the variables that stand for them."""

    def __init__(self, definitions):
        self.written: dict[str, str] = {}
        self.below: dict[str, str] = {}  # what a quotient divides by
        self.least: dict[str, str] = {}  # min(x, y) for -max(-x, -y)
        for d in definitions:
            self.written[d.variable] = self.function(d)
            if d.function == "power" and d.exponent == -1:
                self.below[d.variable] = self.inside(d.terms, d.constant)
            if d.function == "max":
                sides = ((d.terms, d.constant), (d.by, d.by_constant))
                if all(x <= 0 for terms, c in sides for x in (*terms.values(), c)):
                    flipped = (self.sum({k: -x for k, x in t.items()}, (), -c) for t, c in sides)
                    self.least[d.variable] = f"min({', '.join(flipped)})"

    def name(self, k: str) -> str:
        return self.written.get(k) or _quote(k)

    def inside(self, terms, constant) -> str:
        """An argument, in parentheses unless it is a single variable or a function."""
        if len(terms) == 1 and not constant and 1 in terms.values():
            return self.factor(next(iter(terms)))
        return f"({self.sum(terms, (), constant)})"

    def function(self, d) -> str:
        if d.function == "product":
            return f"{self.inside(d.terms, d.constant)} * {self.inside(d.by, d.by_constant)}"
        if d.function == "power" and d.exponent == -1:
            return f"1 / {self.inside(d.terms, d.constant)}"
        if d.function == "power" and d.exponent != 0.5:
            return f"{self.inside(d.terms, d.constant)}^{number(d.exponent)}"
        if d.function == "max":
            return (
                f"max({self.sum(d.terms, (), d.constant)}, {self.sum(d.by, (), d.by_constant)})"
            )
        name = "sqrt" if d.function == "power" else d.function
        return f"{name}({self.sum(d.terms, (), d.constant)})"

    def factor(self, k: str) -> str:
        """A name, or a function that stays together when it is multiplied."""
        text = self.name(k)
        return (
            text
            if k not in self.written or text.endswith(")") and " " not in text
            else f"({text})"
        )

    def product(self, q) -> str:
        if q.a == q.b:
            return f"{self.factor(q.a)}^2"
        for over, under in ((q.a, q.b), (q.b, q.a)):
            if under in self.below:
                return f"{self.factor(over)} / {self.below[under]}"
        return f"{self.factor(q.a)} * {self.factor(q.b)}"

    def sum(self, terms, products=(), offset=0.0) -> str:
        out = []
        parts = []
        for k, c in terms.items():
            if c < 0 and k in self.least:
                parts.append((-c, self.least[k]))
            elif c:
                parts.append((c, self.name(k) if abs(c) == 1 else self.factor(k)))
        parts += [(q.c, self.product(q)) for q in products]
        if offset or not parts:
            parts.append((offset, ""))
        for c, body in parts:
            sign = "-" if c < 0 else "+"
            size = "" if abs(c) == 1 and body else number(abs(c))
            piece = f"{size} {body}".strip()
            out.append((f"{sign} " if out else "-" if c < 0 else "") + piece)
        return " ".join(out)


def dump(p: Problem) -> str:
    """Write a problem in the text format. parse(dump(p)) describes the same model."""
    write, defined = _Writer(p.definitions), {d.variable for d in p.definitions}
    lines = [f"# {p.name}", f"{p.sense}: {write.sum(p.objective, p.quadratic, p.offset)}", ""]
    for r in p.constraints:
        op = "=" if r.op == "==" else r.op
        lines.append(f"{_quote(r.name)}: {write.sum(r.terms)} {op} {number(r.rhs)}")
    lines.append("")
    objective = {*p.objective, *(k for q in p.quadratic for k in (q.a, q.b))}
    mentioned = objective.union(*(r.terms for r in p.constraints))
    for v in p.variables:
        k = _quote(v.name)
        if v.name in defined:
            continue
        if v.kind == "binary" and (v.lb, v.ub) == (0, 1):
            continue
        if v.lb is None and v.ub is None:
            lines.append(f"free {k}")
        elif v.lb is None:
            lines += [f"free {k}", f"{k} <= {number(v.ub)}"]
        elif v.lb == v.ub:
            lines.append(f"{k} = {number(v.lb)}")
        elif v.ub is not None:
            lines.append(f"{number(v.lb)} <= {k} <= {number(v.ub)}")
        elif v.lb or v.name not in mentioned:
            lines.append(f"{k} >= {number(v.lb)}")
    for keyword, kind in (("int", "integer"), ("bin", "binary")):
        names = [_quote(v.name) for v in p.variables if v.kind == kind]
        for i in range(0, len(names), 12):
            lines.append(f"{keyword} {', '.join(names[i : i + 12])}")
    return "\n".join(lines).replace("\n\n\n", "\n\n").strip() + "\n"
