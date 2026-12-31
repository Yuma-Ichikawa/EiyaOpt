"""Plain-text algebra that people type and language models write.

    # Weekly production
    max: 45 chair + 70 desk
    wood: 2 chair + 5 desk <= 100
    labor: 3 chair + 2 desk <= 90
    0 <= chair <= 40
    int chair, desk

Variables exist once they are mentioned and start at zero. A lone variable compared with a
number is a bound unless the line has a label. Unusual names go in backticks.
"""

from __future__ import annotations

import re

from .model import Expr, quicksum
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
_TITLES = {"name", "title", "名前", "モデル"}
_COMPARE = {"<=": "<=", "<": "<=", ">=": ">=", ">": ">=", "=": "==", "==": "=="}
_FLIP = {"<=": ">=", ">=": "<=", "==": "=="}


class _Line:
    def __init__(self, source: str):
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
                if divisor.terms or divisor.quad or not divisor.constant:
                    raise ValueError("you can only divide by a number other than 0")
                value = value / divisor.constant
            elif self.peek()[0] in ("name", "number") or self.peek() == ("op", "("):
                value = value * self.factor()  # 45 x means 45 * x
            else:
                return value

    def factor(self) -> Expr:
        if self.accept("-"):
            return -self.factor()
        if self.accept("+"):
            return self.factor()
        kind, value = self.next()
        if kind == "number":
            base = Expr(None, {}, float(value))
        elif kind == "name":
            base = Expr(None, {value: 1.0})
        elif (kind, value) == ("op", "("):
            base = self.expression()
            if not self.accept(")"):
                raise ValueError("a parenthesis is not closed")
        else:
            raise ValueError(
                "the expression is incomplete" if kind is None else f"unexpected “{value}”"
            )
        if self.accept("^", "**"):
            power = self.next()
            if power != ("number", "2"):
                raise ValueError("the only supported power is 2")
            base = base * base
        return base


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

    def touch(*names):
        for k in names:
            order.setdefault(k, {"kind": "continuous", "lb": 0.0, "ub": None})

    def mention(expr):
        touch(*expr.terms, *(k for pair in expr.quad for k in pair))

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
            line = _Line(source)
            direction = line.word(_GOALS)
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
                mention(goal)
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
                label, line = head.strip().strip("`"), _Line(rest)
            sides, ops = [line.expression()], []
            while op := line.accept(*_COMPARE):
                ops.append(_COMPARE[op])
                sides.append(line.expression())
            if line.peek()[0]:
                raise ValueError(f"unexpected “{line.peek()[1]}”")
            if not ops:
                raise ValueError("a constraint needs <=, >= or =")
            for i, op in enumerate(ops):
                left, right = sides[i], sides[i + 1]
                if left.quad or right.quad:
                    raise ValueError("products of variables are allowed in the objective only")
                if not left.terms and right.terms:
                    left, right, op = right, left, _FLIP[op]
                lone = len(left.terms) == 1 and not right.terms and not left.constant
                mention(left)
                mention(right)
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
    return Problem(
        name=title or "EiyaOpt",
        sense=sense,
        variables=variables,
        objective=goal.terms,
        quadratic=[Product(a=a, b=b, c=c) for (a, b), c in goal.quad.items()],
        offset=goal.constant,
        constraints=rows,
    )


def number(x: float) -> str:
    return str(int(x)) if float(x).is_integer() and abs(x) < 1e15 else repr(float(x))


def _quote(k: str) -> str:
    plain = re.fullmatch(_NAME, k) and k.lower() not in {*_GOALS, *_KINDS, *_TITLES}
    return k if plain and k == k.translate(_SYMBOLS) else f"`{k}`"


def _sum(terms, products=(), offset=0.0) -> str:
    out = []
    parts = [(c, _quote(k)) for k, c in terms.items() if c]
    parts += [
        (q.c, f"{_quote(q.a)}^2" if q.a == q.b else f"{_quote(q.a)} * {_quote(q.b)}")
        for q in products
    ]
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
    lines = [f"# {p.name}", f"{p.sense}: {_sum(p.objective, p.quadratic, p.offset)}", ""]
    for r in p.constraints:
        op = "=" if r.op == "==" else r.op
        lines.append(f"{_quote(r.name)}: {_sum(r.terms)} {op} {number(r.rhs)}")
    lines.append("")
    objective = {*p.objective, *(k for q in p.quadratic for k in (q.a, q.b))}
    mentioned = objective.union(*(r.terms for r in p.constraints))
    for v in p.variables:
        k = _quote(v.name)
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
