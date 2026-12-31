"""Products with a binary variable, replaced by exactly equivalent linear rows."""

from __future__ import annotations

from ...schema import Constraint, Problem, Product, Variable


def linearize(p: Problem):
    """Replace products that contain a binary variable by their exact linear envelope."""
    if not p.quadratic:
        return p, False
    kinds = {v.name: v for v in p.variables}
    terms = dict(p.objective)
    variables, rows, rest = list(p.variables), list(p.constraints), []
    taken = {v.name for v in p.variables} | {r.name for r in p.constraints}
    merged: dict[tuple[str, str], float] = {}
    for q in p.quadratic:
        key = (q.a, q.b) if q.a <= q.b else (q.b, q.a)
        merged[key] = merged.get(key, 0.0) + q.c
    for (a, b), c in merged.items():
        if not c:
            continue
        x, y = kinds[a], kinds[b]
        if x.kind != "binary" and y.kind == "binary":
            x, y = y, x
        if x.kind != "binary":
            rest.append(Product(a=a, b=b, c=c))
            continue
        if x is y:  # x * x == x for a binary variable
            terms[a] = terms.get(a, 0.0) + c
            continue
        lo, hi = y.lb, y.ub
        if lo is None or hi is None:
            rest.append(Product(a=a, b=b, c=c))
            continue
        z = f"{x.name}·{y.name}"
        while z in taken:
            z += "·"
        taken.add(z)
        # z = x * y for x in {0, 1} and lo <= y <= hi
        variables.append(
            Variable(
                name=z,
                kind="integer" if y.kind != "continuous" else "continuous",
                lb=min(lo, 0.0),
                ub=max(hi, 0.0),
            )
        )
        terms[z] = c
        for label, coefficients, op, rhs in (
            ("a", {z: 1.0, x.name: -hi}, "<=", 0.0),
            ("b", {z: 1.0, x.name: -lo}, ">=", 0.0),
            ("c", {z: 1.0, y.name: -1.0, x.name: -lo}, "<=", -lo),
            ("d", {z: 1.0, y.name: -1.0, x.name: -hi}, ">=", -hi),
        ):
            name = f"{z}#{label}"
            while name in taken:
                name += "#"
            taken.add(name)
            rows.append(Constraint(name=name, terms=coefficients, op=op, rhs=rhs))
    return (
        Problem(
            name=p.name,
            sense=p.sense,
            variables=variables,
            constraints=rows,
            objective={k: c for k, c in terms.items() if c},
            quadratic=rest,
            offset=p.offset,
            definitions=p.definitions,
        ),
        True,
    )
