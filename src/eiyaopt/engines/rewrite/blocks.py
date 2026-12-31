"""Models that fall apart into independent groups of variables."""

from __future__ import annotations

from ...schema import Problem

_MOST = 5000


class _Groups:
    """Disjoint sets of names."""

    def __init__(self, names):
        self.parent = {k: k for k in names}

    def find(self, k):
        parent = self.parent
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    def join(self, names):
        first = None
        for k in names:
            root = self.find(k)
            if first is None:
                first = root
            elif root != first:
                self.parent[root] = first
        return first


def _sorted_into(groups: _Groups, items, names) -> dict[str, list]:
    out: dict[str, list] = {}
    for item in items:
        out.setdefault(groups.find(next(iter(names(item)))), []).append(item)
    return out


def split(p: Problem) -> list[Problem] | None:
    """Split a model whose rows, products and functions fall into independent groups."""
    if len(p.constraints) + len(p.quadratic) + len(p.definitions) < 2:
        return None
    groups = _Groups(v.name for v in p.variables)
    if not all(groups.join(k for k, c in r.terms.items() if c) for r in p.constraints):
        return None  # a row without variables
    for q in p.quadratic:
        groups.join((q.a, q.b))
    for d in p.definitions:
        groups.join((d.variable, *d.terms, *d.by))
    members = _sorted_into(groups, p.variables, lambda v: (v.name,))
    if not 2 <= len(members) <= _MOST:
        return None
    rows = _sorted_into(groups, p.constraints, lambda r: (k for k, c in r.terms.items() if c))
    products = _sorted_into(groups, p.quadratic, lambda q: (q.a,))
    functions = _sorted_into(groups, p.definitions, lambda d: (d.variable,))
    if len(rows.keys() | products.keys() | functions.keys()) < 2:
        return None
    parts = [
        p.model_copy(
            update={
                "variables": variables,
                "constraints": rows.get(key, []),
                "quadratic": products.get(key, []),
                "definitions": functions.get(key, []),
                "objective": {
                    v.name: p.objective[v.name] for v in variables if v.name in p.objective
                },
                "offset": 0.0,
            }
        )
        for key, variables in members.items()
    ]
    return sorted(parts, key=lambda q: (len(q.constraints), len(q.variables)))
