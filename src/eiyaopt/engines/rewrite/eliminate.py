"""Decisions that an equation expresses through others leave the search.

Every direction less to divide halves the work many times over, and the curvature of what is left
shows convexity that the equation had hidden.
"""

from __future__ import annotations

from collections.abc import Callable

from ...schema import Constraint, Definition, Problem

_LONGEST = 4  # terms of an equation that is worth using


def _fixed(p: Problem) -> set[str]:
    """Decisions that have to stay: whole numbers, and factors of products of decisions."""
    out = {v.name for v in p.decisions if v.kind != "continuous"}
    for q in p.quadratic:
        out |= {q.a, q.b}
    decisions = {v.name for v in p.decisions}
    for d in p.definitions:
        if (
            d.function == "product"
            and decisions.issuperset(d.terms)
            and decisions.issuperset(d.by)
        ):
            out |= d.terms.keys() | d.by.keys()
    return out


class _Work:
    def __init__(self, p: Problem):
        self.p = p
        self.rows = {r.name: (dict(r.terms), r.op, r.rhs) for r in p.constraints}
        self.goal, self.offset = dict(p.objective), p.offset
        self.definitions = {
            d.variable: [d, dict(d.terms), d.constant, dict(d.by), d.by_constant]
            for d in p.definitions
        }
        self.steps: list[tuple[str, dict[str, float], float]] = []

    @staticmethod
    def replaced(terms, constant, name, form, shift):
        """The sum after name = form + shift."""
        c = terms.pop(name, 0.0)
        if c:
            constant += c * shift
            for k, a in form.items():
                terms[k] = terms.get(k, 0.0) + c * a
                if abs(terms[k]) <= 1e-13 * abs(c * a):
                    del terms[k]
        return constant

    def remove(self, name: str, form: dict[str, float], shift: float):
        self.steps.append((name, form, shift))
        self.offset = self.replaced(self.goal, self.offset, name, form, shift)
        for key, (terms, op, rhs) in self.rows.items():
            if name in terms:
                self.rows[key] = terms, op, rhs - self.replaced(terms, 0.0, name, form, shift)
        for item in self.definitions.values():
            item[2] = self.replaced(item[1], item[2], name, form, shift)
            item[4] = self.replaced(item[3], item[4], name, form, shift)

    def run(self):
        p = self.p
        stay, limits = _fixed(p), {v.name: v for v in p.decisions}
        for r in p.constraints:
            terms, op, rhs = self.rows[r.name]
            if op != "==" or not 2 <= len(terms) <= _LONGEST or not terms.keys() <= limits.keys():
                continue
            most = max(map(abs, terms.values()))
            able = [k for k, c in terms.items() if k not in stay and abs(c) >= 0.05 * most]
            if not able:
                continue
            name = max(able, key=lambda k: abs(terms[k]))
            c = terms.pop(name)
            form = {k: -a / c for k, a in terms.items()}
            del self.rows[r.name]
            v = limits.pop(name)
            self.remove(name, form, rhs / c)
            for op, edge in ((">=", v.lb), ("<=", v.ub)):
                if edge is not None:
                    self.rows[f"{r.name} {op}"] = dict(form), op, edge - rhs / c

    def problem(self) -> Problem:
        gone = {name for name, _, _ in self.steps}
        return self.p.model_copy(update={
            "variables": [v for v in self.p.variables if v.name not in gone],
            "constraints": [
                Constraint(name=k, terms=terms, op=op, rhs=rhs)
                for k, (terms, op, rhs) in self.rows.items() if terms
            ],
            "objective": self.goal,
            "offset": self.offset,
            "definitions": [
                Definition(**d.model_dump(exclude={"terms", "constant", "by", "by_constant"}),
                           terms=terms, constant=constant, by=by, by_constant=by_constant)
                for d, terms, constant, by, by_constant in self.definitions.values()
            ],
        })  # fmt: skip


def eliminate(p: Problem) -> tuple[Problem, Callable[[dict], dict]]:
    """A smaller model, and a function that adds the missing values to a plan for it."""
    work = _Work(p)
    work.run()
    limits = {v.name: v for v in p.variables}

    def restore(values: dict) -> dict:
        out = dict(values)
        for name, form, shift in reversed(work.steps):
            x, v = shift + sum(c * out[k] for k, c in form.items()), limits[name]
            x = x if v.lb is None else max(x, v.lb)
            out[name] = x if v.ub is None else min(x, v.ub)
        return out

    # A row without terms has become a statement about numbers, which the original can judge.
    if not work.steps or any(not terms for terms, _, _ in work.rows.values()):
        return p, dict
    if any(not item[1] and not item[3] for item in work.definitions.values()):
        return p, dict
    return work.problem(), restore
