"""One statement of the text format: its tokens and the expressions in them."""

from __future__ import annotations

import re

from .. import functions
from ..expressions import Definitions, Expr, quicksum

NAME = r"[^\W\d][\w・·]*(?:\[[^\]\n]*\])?"
_TOKEN = re.compile(
    rf"\s*(?:(?P<number>(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)|`(?P<quoted>[^`\n]+)`"
    rf"|(?P<name>{NAME})|(?P<op><=|>=|==|=|<|>|\*\*|[-+*/^(),:]))"
)
SYMBOLS = str.maketrans(
    {
        "≤": "<=", "≦": "<=", "≥": ">=", "≧": ">=", "＝": "=", "＜": "<", "＞": ">",
        "＋": "+", "－": "-", "−": "-", "–": "-", "×": "*", "＊": "*", "⋅": "*", "÷": "/",
        "／": "/", "（": "(", "）": ")", "，": ",", "、": ",", "：": ":", "；": ";",
        "²": "^2", "　": " ", "．": ".", **{chr(0xFF10 + i): str(i) for i in range(10)},
    }
)  # fmt: skip
GOALS = {
    "max": "max", "maximize": "max", "maximise": "max", "最大化": "max",
    "min": "min", "minimize": "min", "minimise": "min", "最小化": "min",
}  # fmt: skip
THEN = {"then", "次に"}
WITHIN = {"within", "許容"}
KINDS = {
    "int": "integer", "integer": "integer", "general": "integer", "整数": "integer",
    "bin": "binary", "binary": "binary", "bool": "binary", "二値": "binary",
    "free": "free", "自由": "free",
}  # fmt: skip
FUNCTIONS = {
    "exp": functions.exp, "log": functions.log, "ln": functions.log, "sqrt": functions.sqrt,
    "sin": functions.sin, "cos": functions.cos, "tan": functions.tan, "tanh": functions.tanh,
    "abs": functions.absolute, "max": functions.maximum, "min": functions.minimum,
}  # fmt: skip
TITLES = {"name", "title", "名前", "モデル"}
COMPARE = {"<=": "<=", "<": "<=", ">=": ">=", ">": ">=", "=": "==", "==": "=="}
FLIP = {"<=": ">=", ">=": "<=", "==": "=="}


class Line:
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

    def compares(self) -> bool:
        return any(t[1] in COMPARE for t in self.tokens if t[0] == "op")

    def end(self):
        if self.peek()[0]:
            raise ValueError(f"unexpected “{self.peek()[1]}”")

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
        call = self.word(FUNCTIONS) if self.peek(1) == ("op", "(") else None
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
