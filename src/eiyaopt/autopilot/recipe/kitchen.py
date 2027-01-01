"""The functions a recipe may call, bound to one model."""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import product

from ... import functions
from ...expressions import Expr, Relation, Var, quicksum
from ...model import Model
from ..material import Row, Table

MAX_LENGTH = 2_000_000


class RecipeError(ValueError):
    """A mistake in a recipe, with the line for the assistant that has to repair it."""


@dataclass
class _Above:
    """amount > 0, which is no limit but a question: is there anything at all?"""

    amount: Expr


@dataclass
class _Off:
    """not choice"""

    choice: Var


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
            "range": self.count, "list": list, "set": set, "dict": self.lookup, "tuple": tuple,
            "sorted": sorted, "reversed": lambda x: list(reversed(x)), "enumerate": enumerate,
            "zip": zip, "any": any, "all": all, "ceil": math.ceil, "floor": math.floor,
            "sqrt": functions.sqrt, "exp": functions.exp, "log": functions.log,
            "product": self.pairs, "next": self.first,
            "trips": self.trips, "carry": self.carry, "clock": self.clock, "distance": self.distance,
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
        if not amount.is_linear or any(c < 0 for c in amount.terms.values()):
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

    # Routes of vehicles that start and end at a depot

    def trips(self, what, depot, stops, vehicles=None):
        """One choice per road between two places. Every stop is left and reached once."""
        stops = [s for s in dict.fromkeys(stops) if s != depot]
        if len(stops) < 2:
            raise ValueError("trips() needs a depot and at least two stops")
        if len(stops) > 300:
            raise ValueError("trips() takes up to 300 stops")
        places = [depot, *stops]
        drive = {(a, b): self.choice(what, a, b) for a in places for b in places if a != b}
        for s in stops:
            self.limit(f"reach {s}", self.total(drive[a, s] for a in places if a != s) == 1)
            self.limit(f"leave {s}", self.total(drive[s, b] for b in places if b != s) == 1)
        if vehicles is not None:
            self.limit("vehicles", self.total(drive[depot, s] for s in stops) <= vehicles)
        return drive

    @staticmethod
    def _stops(drive):
        if not isinstance(drive, dict) or not drive or any(len(k) != 2 for k in drive):
            raise TypeError("The first argument must be what trips() returned")
        depot = next(iter(drive))[0]
        return depot, [b for a, b in drive if a == depot]

    @staticmethod
    def _number_of(table, key, name, default=None):
        """A number from a dictionary, one number for all, or the default."""
        x = table.get(key, default) if isinstance(table, dict) else table
        if x is None:
            x = default
        if isinstance(x, Expr) or not isinstance(x, (int, float)):
            place = " → ".join(map(str, key)) if isinstance(key, tuple) else key
            raise ValueError(f"{name} has no number for {place}")  # noqa: TRY004
        return x

    def _ways(self, ways, drive, name) -> dict:
        """A number for every road, from a table with a row and a column per place, from a table
        with one row per road, or from a dictionary."""
        known = self.columns.get(id(ways))
        if known is not None:
            places = {str(p) for road in drive for p in road}
            first, *others = known
            found = {}
            if sum(c.strip() in places for c in others) >= 2:
                for row in ways:
                    for c in others:
                        found[str(row[first]).strip(), c.strip()] = row[c]
            elif len(known) >= 3:  # from, to, number
                number = next(
                    (c for c in known[2:] if all(isinstance(r[c], (int, float)) for r in ways)), known[2]
                )  # fmt: skip
                for row in ways:
                    found[str(row[first]).strip(), str(row[known[1]]).strip()] = row[number]
            ways = found
        elif isinstance(ways, dict) and ways and all(isinstance(v, dict) for v in ways.values()):
            ways = {(a, b): x for a, row in ways.items() for b, x in row.items()}
        if isinstance(ways, Expr) or not isinstance(ways, (dict, int, float)):
            raise TypeError(f"{name} needs the table of distances or times between the places")
        out = {}
        for a, b in drive:
            x = ways
            if isinstance(ways, dict):
                a1, b1 = str(a).strip(), str(b).strip()
                x = next(
                    (
                        ways[k]
                        for k in ((a, b), (a1, b1), (b, a), (b1, a1))
                        if ways.get(k) is not None
                    ),
                    None,
                )
            out[a, b] = self._number_of({(a, b): x}, (a, b), name)
        return out

    def distance(self, drive, ways):
        """The sum over all roads that are driven."""
        self._stops(drive)
        way = self._ways(ways, drive, "distance()")
        return self.total(way[k] * y for k, y in drive.items())

    def carry(self, drive, what, amounts, max=None):
        """What a vehicle has loaded after every stop. It never exceeds the room."""
        _, stops = self._stops(drive)
        if max is None:
            raise TypeError("carry() needs max, the room of a vehicle")
        q = {s: self._number_of(amounts, s, "carry()") for s in stops}
        if too_much := [s for s in stops if q[s] > max or q[s] < 0]:
            raise ValueError(f"{too_much[0]} needs {q[too_much[0]]}, and a vehicle holds {max}")
        load = {s: self.number(what, s, min=q[s], max=max) for s in stops}
        for (a, b), y in drive.items():
            if a in load and b in load:
                self.limit(f"{what} {a} → {b}", load[a] + q[b] - load[b] <= max * (1 - y))
        return load

    def clock(self, drive, what, minutes, stay=0, opens=0, closes=None, latest=None):
        """When a vehicle arrives at every stop. It leaves the depot at 0 and may wait."""
        depot, stops = self._stops(drive)
        way = self._ways(minutes, drive, "clock()")
        rest = {s: self._number_of(stay, s, "stay", 0) for s in stops}
        early = {s: self._number_of(opens, s, "opens", 0) for s in stops}
        longest = latest
        if longest is None:
            longest = sum(rest.values()) + 2 * sum(
                max(way[a, b] for a, b in drive if a == s) for s in stops
            ) + max(early.values())  # fmt: skip
        late = {s: min(longest, self._number_of(closes, s, "closes", longest)) for s in stops}
        if never := [s for s in stops if max(early[s], way[depot, s]) > late[s]]:
            raise ValueError(f"{never[0]} cannot be reached before it closes")
        at = {s: self.number(what, s, min=early[s], max=late[s]) for s in stops}
        for (a, b), y in drive.items():
            label = f"{what} {a} → {b}"
            if a == depot:
                self.limit(label, at[b] >= way[a, b] * y)
            elif b == depot:
                if latest is not None:
                    self.limit(label, at[a] + (rest[a] + way[a, b]) * y <= latest)
            else:
                go = rest[a] + way[a, b]
                self.limit(label, at[a] + go - at[b] <= (late[a] + go - early[b]) * (1 - y))
        return at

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
        if relation.expr.is_number:
            x = relation.expr.constant
            held = {"<=": x <= 1e-9, ">=": x >= -1e-9, "==": abs(x) <= 1e-9}[relation.op]
            if held:  # both sides cancel out, so the rule says nothing
                self.effect.setdefault(self.line, []).append((str(name), True))
            return self.limit(name, held)
        label = self._label(name)
        self.model.add(relation, label)
        low, high = self.model.bounds(self.model.lower(relation.expr))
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
        values = [*x.terms.values(), *x.quad.values(), *x.squares.values()]
        if values and x.constant <= 0 and all(c < 0 for c in values):
            opposite(-x)
        else:
            wanted(x)

    def now(self, decision, amount):
        if not isinstance(decision, Var):
            raise TypeError("today(decision, amount) needs one decision")
        self.today[decision.name] = float(amount or 0)

    # Data

    def lookup(self, items=(), **more):
        """dict(...), where a table becomes its rows by their first column."""
        known = self.columns.get(id(items))
        if known is not None:
            return {row[known[0]]: row for row in items} | more
        return dict(items, **more)

    def heads(self, table):
        known = list(table) if isinstance(table, Row) else self.columns.get(id(table))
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
