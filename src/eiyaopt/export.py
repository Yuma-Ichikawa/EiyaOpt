"""Write models for other tools. Names those formats cannot hold are replaced and listed."""

from __future__ import annotations

import re

from . import text
from .engines.rewrite import functions
from .schema import Problem
from .text import number

FORMATS = ("text", "json", "lp", "mps", "python")


def _safe(names, prefix):
    out, used = {}, {n for n in names if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,200}", n)}
    reserved = re.compile(
        r"(?i)[ei]\d*|inf(inity)?|free|st|end|bounds?|bin\w*|gen\w*|subject|m(ax|in)\w*"
    )
    for i, name in enumerate(names):
        label = name
        if name not in used or reserved.fullmatch(name):
            label = f"{prefix}{i}"
            while label in used:
                label += "_"
        out[name] = label
    return out


def _plain(p: Problem) -> Problem:
    """The model without functions, for formats that have none."""
    if p.goals:
        raise ValueError(
            "The LP and MPS formats hold a single goal here. Choose text, JSON or Python"
        )
    q = functions.linearize(p) if p.definitions else p
    if q is None:
        raise ValueError(
            "The LP and MPS formats cannot hold nonlinear functions. Choose text, JSON or Python"
        )
    return q


def to_lp(p: Problem) -> str:
    p = _plain(p)
    var = _safe([v.name for v in p.variables], "x")
    row = _safe([r.name for r in p.constraints], "c")

    def linear(terms):
        parts = [
            f"{'-' if c < 0 else '+'} {number(abs(c))} {var[k]}" for k, c in terms.items() if c
        ]
        lines = [" ".join(parts[i : i + 8]) for i in range(0, len(parts), 8)]
        return "\n   ".join(lines) or f"0 {var[p.variables[0].name]}"

    out = [f"\\ {line}" for line in p.name.splitlines()]
    out += [f"\\ {b} = {a}" for a, b in (*var.items(), *row.items()) if a != b]
    out.append("Maximize" if p.sense == "max" else "Minimize")
    goal = linear(p.objective)
    if p.quadratic:
        terms = [
            f"{'-' if q.c < 0 else '+'} {number(2 * abs(q.c))} "
            + (f"{var[q.a]} ^ 2" if q.a == q.b else f"{var[q.a]} * {var[q.b]}")
            for q in p.quadratic
        ]
        goal += " + [ " + " ".join(terms) + " ] / 2"
    if p.offset:
        goal += f" {'-' if p.offset < 0 else '+'} {number(abs(p.offset))}"
    out += [f" obj: {goal}", "Subject To"]
    for r in p.constraints:
        out.append(
            f" {row[r.name]}: {linear(r.terms)} {'=' if r.op == '==' else r.op} {number(r.rhs)}"
        )
    out.append("Bounds")
    for v in p.variables:
        lo = "-inf" if v.lb is None else number(v.lb)
        hi = "+inf" if v.ub is None else number(v.ub)
        if (v.lb, v.ub) == (None, None):
            out.append(f" {var[v.name]} free")
        elif v.kind != "binary" or (v.lb, v.ub) != (0, 1):
            out.append(f" {lo} <= {var[v.name]} <= {hi}")
    for title, kind in (("General", "integer"), ("Binary", "binary")):
        names = [
            var[v.name]
            for v in p.variables
            if v.kind == kind or (kind == "integer" and v.kind == "binary" and v.lb == v.ub)
        ]
        if kind == "binary":
            names = [var[v.name] for v in p.variables if v.kind == "binary" and v.lb != v.ub]
        if names:
            out += [title, *(" " + " ".join(names[i : i + 10]) for i in range(0, len(names), 10))]
    return "\n".join([*out, "End", ""])


def to_mps(p: Problem) -> str:
    p = _plain(p)
    if p.quadratic:
        raise ValueError(
            "The MPS format does not support quadratic objectives. Choose the LP format"
        )
    var = _safe([v.name for v in p.variables], "x")
    row = _safe([r.name for r in p.constraints], "c")
    title = re.sub(r"[^A-Za-z0-9_.-]+", "_", p.name).strip("_") or "eiyaopt"
    out = [f"* {b} = {a}" for a, b in (*var.items(), *row.items()) if a != b]
    out += [f"NAME {title}", "OBJSENSE", f"    {p.sense.upper()}", "ROWS", " N  __obj__"]
    kinds = {"<=": "L", ">=": "G", "==": "E"}
    out += [f" {kinds[r.op]}  {row[r.name]}" for r in p.constraints]
    out.append("COLUMNS")
    columns: dict[str, list] = {v.name: [] for v in p.variables}
    for k, c in p.objective.items():
        columns[k].append(("__obj__", c))
    for r in p.constraints:
        for k, c in r.terms.items():
            if c:
                columns[k].append((row[r.name], c))
    whole = False
    for i, v in enumerate(p.variables):
        if (v.kind != "continuous") != whole:
            whole = not whole
            out.append(f"    M{i}  'MARKER'  '{'INTORG' if whole else 'INTEND'}'")
        for label, c in columns[v.name] or [("__obj__", 0.0)]:
            out.append(f"    {var[v.name]}  {label}  {number(c)}")
    if whole:
        out.append("    MEND  'MARKER'  'INTEND'")
    out.append("RHS")
    if p.offset:
        out.append(f"    RHS  __obj__  {number(-p.offset)}")
    out += [f"    RHS  {row[r.name]}  {number(r.rhs)}" for r in p.constraints if r.rhs]
    out.append("BOUNDS")
    for v in p.variables:
        k = var[v.name]
        if v.lb is None and v.ub is None:
            out.append(f" FR BND  {k}")
        elif v.lb == v.ub:
            out.append(f" FX BND  {k}  {number(v.lb)}")
        else:
            out.append(f" MI BND  {k}" if v.lb is None else f" LO BND  {k}  {number(v.lb)}")
            out.append(f" PL BND  {k}" if v.ub is None else f" UP BND  {k}  {number(v.ub)}")
    return "\n".join([*out, "ENDATA", ""])


_PYTHON = {"abs": "absolute", "max": "maximum", "power": "sqrt"}


def to_python(p: Problem) -> str:
    ident = {v.name: f"x[{v.name!r}]" for v in p.variables}

    def expr(terms, products=(), offset=0.0):
        parts = [(c, ident[k]) for k, c in terms.items() if c]
        parts += [(q.c, f"{ident[q.a]} * {ident[q.b]}") for q in products]
        if offset:
            parts.append((offset, ""))
        out = ""
        for c, body in parts:
            size = number(abs(c)) + (" * " if body else "")
            out += (" - " if c < 0 else " + ") if out else ("-" if c < 0 else "")
            out += ("" if abs(c) == 1 and body else size) + body
        return out or "0"

    def function(d):
        inside, by = expr(d.terms, (), d.constant), expr(d.by, (), d.by_constant)
        if d.function == "product":
            return f"({inside}) * ({by})"
        if d.function == "max":
            return f"maximum({inside}, {by})"
        if d.function == "power" and d.exponent != 0.5:
            return f"({inside}) ** {number(d.exponent)}"
        return f"{_PYTHON.get(d.function, d.function)}({inside})"

    used = {_PYTHON.get(d.function, d.function) for d in p.definitions} - {"product"}
    if not any(d.function == "power" and d.exponent == 0.5 for d in p.definitions):
        used.discard("sqrt")
    imports = ", ".join(["Model", *sorted(used)])
    lines = [f"from eiyaopt import {imports}", "", f"m = Model({p.name!r})", "x = {}"]
    for v in p.decisions:
        options = [repr(v.name)]
        if v.kind != "continuous":
            options.append(repr(v.kind))
        if v.lb != 0:
            options.append(f"lb={v.lb if v.lb is None else number(v.lb)}")
        if v.ub is not None and (v.kind, v.ub) != ("binary", 1):
            options.append(f"ub={number(v.ub)}")
        lines.append(f"{ident[v.name]} = m.var({', '.join(options)})")
    lines += [f"{ident[d.variable]} = {function(d)}" for d in p.definitions]
    lines.append("")
    for r in p.constraints:
        if any(r.terms.values()):
            lines.append(f"m.add({expr(r.terms)} {r.op} {number(r.rhs)}, {r.name!r})")
    goal = expr(p.objective, p.quadratic, p.offset)
    lines.append(f"m.{'maximize' if p.sense == 'max' else 'minimize'}({goal})")
    for g in p.goals:
        more = f", within={number(g.within)}" if g.within else ""
        value = expr(g.objective, (), g.offset)
        lines.append(
            f"m.then_{'maximize' if g.sense == 'max' else 'minimize'}({value}, {g.name!r}{more})"
        )
    lines.append("")
    lines += [
        "result = m.solve()",
        "print(result.status, result.objective)",
        "print(result.values)",
    ]
    return "\n".join(lines) + "\n"


def export(p: Problem, form: str) -> str:
    writers = {
        "text": text.dump,
        "json": lambda q: q.model_dump_json(indent=2) + "\n",
        "lp": to_lp,
        "mps": to_mps,
        "python": to_python,
    }
    if form not in writers:
        raise ValueError(f"Choose a format from {', '.join(FORMATS)}")
    return writers[form](p)
