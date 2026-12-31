"""Read models in the text format, one statement after the other."""

from __future__ import annotations

import re

from ..expressions import Definitions, Expr
from ..schema import Constraint, Goal, Problem, Product, Variable
from .line import COMPARE, FLIP, GOALS, KINDS, SYMBOLS, THEN, TITLES, WITHIN, Line

_THEN = re.compile(
    rf"\s*(?:{'|'.join(THEN)})\s+(\S+?)\s*(?::|\s)"
    rf"\s*(?:(?:{'|'.join(WITHIN)})\s+(\d+(?:\.\d+)?)\s*%\s*:)?\s*(.*)$",
    re.IGNORECASE,
)


def _statements(text: str):
    """Join continued lines and yield (line number, statement, first comment)."""
    pending, start = "", 0
    for number, raw in enumerate(text.translate(SYMBOLS).splitlines(), 1):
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


class _Reader:
    """Collects what the statements say about one model."""

    def __init__(self):
        self.made = Definitions()
        self.variables: dict[str, dict] = {}
        self.rows: list[Constraint] = []
        self.names: set[str] = set()  # of rows
        self.goal: Expr | None = None
        self.further: list[tuple[str | None, str, Expr, float]] = []
        self.sense = "min"
        self.title: str | None = None

    def touch(self, *names):
        for k in names:
            self.variables.setdefault(k, {"kind": "continuous", "lb": 0.0, "ub": None})

    def bound(self, k: str, op: str, value: float):
        self.touch(k)
        if op != "<=":
            self.variables[k]["lb"] = value
        if op != ">=":
            self.variables[k]["ub"] = value

    def statement(self, source: str):
        head = re.match(r"\s*([^\s:]+)\s*:\s*(\S.*)$", source)
        if head and head[1].lower() in TITLES and not re.search(r"[<>=]", head[2]):
            self.title = head[2].strip()
            return
        if (then := _THEN.match(source)) and then[1].lower() in GOALS:
            self.another(GOALS[then[1].lower()], then[2], then[3])
            return
        line = Line(source, self.made)
        direction = None if line.calls_and_compares() else line.word(GOALS)
        if direction and line.peek(1)[1] not in ("+", "-", "*", "<=", ">=", "=", "<", ">"):
            self.objective(line, direction)
        elif line.word(KINDS) and not line.compares():
            self.declaration(line)
        else:
            self.constraint(line, source)

    def objective(self, line: Line, direction: str):
        line.next()
        line.accept(":")
        if self.goal is not None:
            raise ValueError("there are two objectives")
        self.goal, self.sense = line.expression(), direction
        if line.accept("="):  # max: profit = 3 x + 2 y
            self.goal = line.expression()
        line.end()
        self.touch(*line.names)

    def another(self, direction: str, share: str | None, rest: str):
        """then min within 5%: overtime = 3 x + 2 y"""
        if self.goal is None:
            raise ValueError("a further goal comes after the first one")
        line, label = Line(rest, self.made), None
        if line.peek()[0] == "name" and line.peek(1) == ("op", "="):
            label = line.next()[1]
            line.next()
        value = line.expression()
        line.end()
        self.touch(*line.names)
        self.further.append((label, direction, value, float(share or 0) / 100))

    def declaration(self, line: Line):
        """int a, b or bin a, b or free a, b"""
        kind = line.word(KINDS)
        line.next()
        line.accept(":")
        while line.peek()[0]:
            token, k = line.next()
            if token != "name":
                raise ValueError(f"expected a variable name, found “{k}”")
            self.touch(k)
            if kind == "free":
                self.variables[k]["lb"] = None
            else:
                self.variables[k]["kind"] = kind
            line.accept(",")

    def constraint(self, line: Line, source: str):
        label = None
        if line.peek()[0] in ("name", "number") and line.peek(1) == ("op", ":"):
            label = line.next()[1]
            line.next()
        elif ":" in source:
            head, _, rest = source.partition(":")
            label, line = head.strip().strip("`"), Line(rest, self.made)
        sides, ops = [line.expression()], []
        while op := line.accept(*COMPARE):
            ops.append(COMPARE[op])
            sides.append(line.expression())
        line.end()
        self.touch(*line.names)
        if not ops:
            raise ValueError("a constraint needs <=, >= or =")
        for i, op in enumerate(ops):
            part = f"{label}#{i + 1}" if label and len(ops) > 1 else label
            self.relation(self.made.lower(sides[i]), op, self.made.lower(sides[i + 1]), part)

    def relation(self, left: Expr, op: str, right: Expr, label: str | None):
        if not left.terms and right.terms:
            left, right, op = right, left, FLIP[op]
        lone = next(iter(left.terms)) if len(left.terms) == 1 and not left.constant else None
        if label is None and lone in self.variables and not right.terms and left.terms[lone] == 1:
            self.bound(lone, op, right.constant)
            return
        expr = left - right
        key = label or f"c{len(self.rows) + 1}"
        while key in self.names:
            if label:
                raise ValueError(f"duplicate constraint name {key}")
            key += "'"
        self.names.add(key)
        self.rows.append(Constraint(name=key, terms=expr.terms, op=op, rhs=0.0 - expr.constant))

    def problem(self, title: str | None) -> Problem:
        if self.goal is None:
            raise ValueError("Write an objective line that starts with “max:” or “min:”")
        if not self.variables:
            raise ValueError("The model has no variables")
        variables = []
        for k, v in self.variables.items():
            if v["kind"] == "binary":
                v["lb"], v["ub"] = max(0.0, v["lb"] or 0.0), 1.0 if v["ub"] is None else v["ub"]
            variables.append(Variable(name=k, **v))
        goals = []
        for i, (label, direction, value, share) in enumerate(self.further):
            plain = self.made.lower(value)
            goals.append(
                Goal(
                    name=label or f"goal {i + 2}", sense=direction, objective=plain.terms,
                    offset=plain.constant, within=share,
                )
            )  # fmt: skip
        goal = self.made.finish(self.goal)
        return Problem(
            name=self.title or title or "EiyaOpt",
            sense=self.sense,
            variables=[*variables, *self.made.variables()],
            objective=goal.terms,
            quadratic=[Product(a=a, b=b, c=c) for (a, b), c in goal.quad.items()],
            offset=goal.constant,
            constraints=self.rows,
            definitions=list(self.made.made.values()),
            goals=goals,
        )


def parse(text: str, name: str | None = None) -> Problem:
    """Read the text format. Errors name the line in question."""
    if len(text) > 20_000_000:
        raise ValueError("The input is too large")
    read = _Reader()
    for number, source in _statements(text):
        try:
            read.statement(source)
        except (ValueError, TypeError) as exc:
            message = exc.errors()[0]["msg"] if hasattr(exc, "errors") else str(exc)
            raise ValueError(f"Line {number}: {message}") from None
    first = re.match(r"\s*(?:#|//)\s*(\S.*?)\s*(?:\n|$)", text)
    return read.problem(name or (first[1][:256] if first and first[1].isprintable() else None))
