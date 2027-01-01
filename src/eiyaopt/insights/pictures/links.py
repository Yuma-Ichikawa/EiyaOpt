"""Who delivers to whom, and what goes into which box.

Everybody who needs something has one row that says how much. What they get comes from sources,
which have a room of their own, a price for being used, or both.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ...schema import Problem
from .layout import positions
from .names import keys, labels


@dataclass
class _Source:
    gets: dict[str, float] = field(default_factory=dict)  # decision -> room it takes per unit
    room: float | None = None
    switch: str | None = None  # the decision to use it at all


def links(p: Problem, values) -> dict | None:
    needs = _needs(p)
    sources = _sources(p, values, {k for row in needs for k in row})
    of = {k: s for s, source in enumerate(sources) for k in source.gets}
    needs = [row for row in needs if row.keys() <= of.keys()]
    if len(needs) < 2 or len({of[k] for row in needs for k in row}) < 2:
        return None
    if any(len({of[k] for k in row}) < len(row) for row in needs):
        return None  # one source reaches somebody in two ways
    kinds = {v.name: v.kind for v in p.variables}
    taken = [k for row in needs for k in row]
    if len(set(taken)) < len(taken):
        return None
    for source in sources:
        source.gets = {k: w for k, w in source.gets.items() if k in set(taken)}
    sources = [s for s in sources if s.gets]
    of = {k: s for s, source in enumerate(sources) for k in source.gets}
    names = [
        keys(s.switch)[-1]
        if s.switch and len({keys(q.switch)[-1] for q in sources if q.switch}) == len(sources)
        else label
        for s, label in zip(sources, labels([list(s.gets) for s in sources]), strict=True)
    ]
    people = labels([list(row) for row in needs])
    binary = all(kinds[k] == "binary" for k in taken)
    weights = {w for s in sources for w in s.gets.values()}
    whole = all(abs(values.get(k, 0) - round(values.get(k, 0))) < 1e-6 for k in taken)
    bounded = all(s.room is not None for s in sources)
    amount = {k: values.get(k, 0) * (sources[of[k]].gets[k] if bounded else 1.0) for k in taken}
    used = [k for k in taken if amount[k] > 1e-7]
    if binary and bounded and len(weights) > 1 and whole:
        return _boxes(sources, needs, names, people, amount)
    if binary and not any(s.switch for s in sources):
        return None  # a grid shows who does what
    if len(sources) <= 16 and len(needs) <= 40 and len(used) <= 120:
        return _flows(sources, needs, names, people, amount, of)
    if p.sense == "min" and len(needs) <= 400 and len(sources) <= 400:
        return _map(p, sources, needs, names, people, amount, of)
    return None


def _needs(p: Problem) -> list[dict[str, float]]:
    """Rows such as x1 + x2 + x3 >= 5, as long as no decision is in two of them."""
    rows, seen, switches = [], {}, _switches(p)
    for r in p.constraints:
        terms = {k: c for k, c in r.terms.items() if c}
        if r.op == "<=" or r.rhs <= 0 or len(terms) < 2 or min(terms.values()) <= 0:
            continue
        if not switches.isdisjoint(terms):
            continue
        if len(set(terms.values())) > 1:
            continue
        for k in terms:
            seen[k] = seen.get(k, 0) + 1
        rows.append(terms)
    return [row for row in rows if all(seen[k] == 1 for k in row)]


def _switches(p: Problem) -> set[str]:
    """Decisions that only allow others, such as y in x1 + x2 <= 100 y."""
    kinds = {v.name: v.kind for v in p.variables}
    out = set()
    for r in p.constraints:
        sign = 1.0 if r.op == "<=" else -1.0
        negative = [k for k, c in r.terms.items() if sign * c < 0]
        if r.op != "==" and sign * r.rhs >= 0 and len(negative) == 1 and len(r.terms) > 1:
            out |= {k for k in negative if kinds[k] == "binary"}
    return out


def _sources(p: Problem, values, decisions: set[str]) -> list[_Source]:
    limits = {v.name: v for v in p.variables}
    full, single = [], {}
    for r in p.constraints:
        if r.op == "==":
            continue
        sign = 1.0 if r.op == "<=" else -1.0
        terms = {k: sign * c for k, c in r.terms.items() if c}
        rest = {k: c for k, c in terms.items() if k not in decisions}
        gets = {k: c for k, c in terms.items() if k in decisions}
        if not gets or min(gets.values()) <= 0 or len(rest) > 1:
            continue
        switch, room = None, sign * r.rhs
        if rest:
            ((other, c),) = rest.items()
            if c >= 0:
                continue
            if limits[other].kind == "binary":
                switch, room = other, room - c
            else:  # a common limit that is decided as well, such as the latest end
                room -= c * values.get(other, 0)
        if len(gets) == 1 and switch:
            single.setdefault(switch, {}).update(gets)
        elif len(gets) > 1 and room > 0:
            # Room for everybody is no limit, only a way to write the switch.
            most = math.fsum(
                c * (math.inf if limits[k].ub is None else limits[k].ub) for k, c in gets.items()
            )
            full.append(_Source(gets, None if switch and room >= most - 1e-9 else room, switch))
    out, seen = [], set()
    for s in sorted(full, key=lambda s: -len(s.gets)):
        if seen.isdisjoint(s.gets):
            seen |= s.gets.keys()
            out.append(s)
    for switch, gets in single.items():
        if seen.isdisjoint(gets):
            seen |= gets.keys()
            out.append(_Source({k: 1.0 for k in gets}, None, switch))
    return out


def _boxes(sources, needs, names, people, amount) -> dict | None:
    who = {k: i for i, row in enumerate(needs) for k in row}
    boxes = []
    for source, name in zip(sources, names, strict=True):
        inside = [
            {"name": people[who[k]], "size": amount[k]} for k in source.gets if amount[k] > 1e-7
        ]
        if inside:
            inside.sort(key=lambda x: -x["size"])
            boxes.append({"name": name, "room": source.room, "items": inside})
    if not boxes or len(boxes) > 60:
        return None
    return {"kind": "boxes", "boxes": boxes, "unused": len(sources) - len(boxes)}


def _flows(sources, needs, names, people, amount, of) -> dict | None:
    lines = [
        {"from": of[k], "to": i, "value": amount[k]}
        for i, row in enumerate(needs)
        for k in row
        if amount[k] > 1e-7
    ]
    if len(lines) < 2:
        return None
    sent = [0.0] * len(sources)
    for line in lines:
        sent[line["from"]] += line["value"]
    return {
        "kind": "flows",
        "sources": [
            {"name": name, "room": s.room, "used": sent[j]}
            for j, (s, name) in enumerate(zip(sources, names, strict=True))
        ],
        "targets": [{"name": name} for name in people],
        "lines": lines,
    }


def _map(p, sources, needs, names, people, amount, of) -> dict | None:
    """Sites and the people they serve, arranged by what it costs to reach them."""
    m, n = len(sources), len(needs)
    cost = np.full((m, n), np.inf)
    for i, row in enumerate(needs):
        for k in row:
            cost[of[k], i] = p.objective.get(k, 0.0)
    if not (cost[np.isfinite(cost)] >= 0).all() or not cost[np.isfinite(cost)].any():
        return None
    distance = np.full((m + n, m + n), np.inf)
    distance[:m, m:], distance[m:, :m] = cost, cost.T
    at = positions(distance)
    used = {of[k] for k in amount if amount[k] > 1e-7}
    places = [
        {"name": name, "x": at[j][0], "y": at[j][1], "role": "site" if j in used else "closed"}
        for j, name in enumerate(names)
    ]
    places += [
        {"name": name, "x": at[m + i][0], "y": at[m + i][1], "role": "customer"}
        for i, name in enumerate(people)
    ]
    ways: dict[int, dict] = {}
    for i, row in enumerate(needs):
        for k in row:
            if amount[k] > 1e-7:
                way = ways.setdefault(of[k], {"site": of[k], "to": [], "cost": 0.0})
                way["to"].append(m + i)
                way["cost"] += p.objective.get(k, 0.0) * amount[k]
    return {
        "kind": "map",
        "what": "sites",
        "places": places,
        "ways": [ways[j] for j in sorted(ways)],
    }
