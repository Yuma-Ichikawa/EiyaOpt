"""Round trips and deliveries as lines on a map."""

from __future__ import annotations

import numpy as np

from ...engines.structures import tour
from ...engines.structures.routes import model
from ...schema import Problem
from .layout import positions
from .names import base, labels

_MOST_PLACES = 300


def _place(name, at, role) -> dict:
    return {"name": name, "x": at[0], "y": at[1], "role": role}


def routes(p: Problem, values) -> dict | None:
    d = model.recognize(p)
    if d is None or len(d.cost) > _MOST_PLACES:
        return None
    n = len(d.cost) - 1
    after = {i: j for (i, j), k in d.arcs.items() if i and values.get(k, 0) > 0.5}
    plan = []
    for (i, j), k in sorted(d.arcs.items()):
        if i == 0 and values.get(k, 0) > 0.5:
            stops = [j]
            while after.get(stops[-1]) and len(stops) <= n:
                stops.append(after[stops[-1]])
            plan.append(stops)
    if sorted(s for stops in plan for s in stops) != list(range(1, n + 1)):
        return None
    out: list[list[str]] = [[] for _ in range(n + 1)]
    for (i, _), k in d.arcs.items():
        out[i].append(k)
    names = labels(out)
    cost = d.cost if p.sense == "min" else -d.cost
    at = positions(np.abs(d.cost))
    places = [_place(names[0], at[0], "depot")]
    for i in range(1, n + 1):
        notes = [[base(c[i - 1]), values[c[i - 1]]] for c in d.levels]
        places.append(_place(names[i], at[i], "stop") | {"notes": notes})
    groups = []
    for stops in plan:
        way = [0, *stops, 0]
        groups.append({"places": way, "cost": float(cost[way[:-1], way[1:]].sum())})
    return {"kind": "map", "what": "routes", "places": places, "ways": groups}


def trip(p: Problem, values) -> dict | None:
    d = tour.recognize(p)
    if d is None or len(d.order) > _MOST_PLACES:
        return None
    n = len(d.order)
    cost = np.full((n, n), np.inf)
    out: list[list[str]] = [[] for _ in range(n)]
    after = {}
    for (i, j), k in d.arcs.items():
        cost[i, j] = p.objective.get(k, 0.0)
        out[i].append(k)
        if values.get(k, 0) > 0.5:
            after[i] = j
    way = [0]
    while len(way) <= n and after.get(way[-1]):
        way.append(after[way[-1]])
    if len(way) != n:
        return None
    way.append(0)
    at = positions(np.abs(cost))
    places = [_place(name, at[i], "stop") for i, name in enumerate(labels(out))]
    total = float(cost[way[:-1], way[1:]].sum())
    return {
        "kind": "map",
        "what": "trip",
        "places": places,
        "ways": [{"places": way, "cost": total}],
    }


def network(p: Problem, values) -> dict | None:
    """Flows between places whose rows say: what leaves minus what arrives is the supply."""
    ends: dict[str, list[tuple[int, float]]] = {}
    places, supply = [], []
    for r in p.constraints:
        terms = {k: c for k, c in r.terms.items() if c}
        # A place with one pipe has a row with one term. Other such rows are limits.
        if (len(terms) < 2 and r.op != "==") or set(map(abs, terms.values())) != {1}:
            continue
        for k, c in terms.items():
            ends.setdefault(k, []).append((len(places), c))
        places.append(r.name)
        supply.append(r.rhs)
    arcs = {
        k: tuple(i for i, _ in sorted(v, key=lambda e: -e[1]))
        for k, v in ends.items()
        if len(v) == 2 and v[0][1] == -v[1][1]
    }
    if len(arcs) < len(p.variables) or not 4 <= len(places) <= 60 or len(arcs) > 400:
        return None
    hops = np.full((len(places), len(places)), np.inf)
    for i, j in arcs.values():
        hops[i, j] = hops[j, i] = 1.0
    at = positions(hops)
    lines = [
        {"from": i, "to": j, "value": float(values.get(k, 0)), "name": k}
        for k, (i, j) in arcs.items()
    ]
    if not any(line["value"] > 1e-7 for line in lines):
        return None
    return {
        "kind": "map",
        "what": "network",
        "places": [
            _place(name, at[i], "site" if supply[i] else "stop") | {"notes": [["", supply[i]]]}
            for i, name in enumerate(places)
        ],
        "lines": lines,
    }
