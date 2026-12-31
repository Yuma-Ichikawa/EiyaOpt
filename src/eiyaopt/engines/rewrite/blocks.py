"""Models that fall apart into independent groups of variables."""

from __future__ import annotations

from ...schema import Problem


def split(p: Problem) -> list[Problem] | None:
    """Split a model whose constraints fall into independent groups of variables."""
    if p.quadratic or len(p.constraints) < 2:
        return None
    parent = {v.name: v.name for v in p.variables}

    def find(k):
        while parent[k] != k:
            parent[k] = parent[parent[k]]
            k = parent[k]
        return k

    for r in p.constraints:
        names = [k for k, c in r.terms.items() if c]
        if not names:
            return None
        root = find(names[0])
        for k in names[1:]:
            other = find(k)
            if other != root:
                parent[other] = root
    groups: dict[str, list] = {}
    for v in p.variables:
        groups.setdefault(find(v.name), []).append(v)
    if len(groups) < 2 or len(groups) > 5000:
        return None
    rows: dict[str, list] = {}
    for r in p.constraints:
        rows.setdefault(find(next(k for k, c in r.terms.items() if c)), []).append(r)
    if len(rows) < 2:
        return None
    parts = []
    for key, members in groups.items():
        names = {v.name for v in members}
        parts.append(
            p.model_copy(
                update={
                    "variables": members,
                    "constraints": rows.get(key, []),
                    "objective": {k: c for k, c in p.objective.items() if k in names}
                    if len(groups) < 50
                    else {v.name: p.objective[v.name] for v in members if v.name in p.objective},
                    "offset": 0.0,
                }
            )
        )
    return sorted(parts, key=lambda q: (len(q.constraints), len(q.variables)))
