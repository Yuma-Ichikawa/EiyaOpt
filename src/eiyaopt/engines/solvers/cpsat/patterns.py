"""Machines and vehicle routes inside of integer rows. The rows already imply what is found."""

from __future__ import annotations


def machines(rows, lo, hi) -> list[list[tuple[int, int]]]:
    """Groups of tasks that never overlap, read from pairs of big-M rows.

        s_i - s_j - M y <= -p_i        (y = 0: i ends before j starts)
        s_j - s_i + M y <= M - p_j     (y = 1: j ends before i starts)

    Each pair is a disjunction for either value of y. Pairs that form a clique share a machine.
    The result is only used to add constraints that these rows already imply.
    """
    # (y, before, after) -> pause that is enforced for y = 0 and for y = 1
    half: dict[tuple[int, int, int], dict[int, int]] = {}
    for index, coef, low, high in rows:
        if len(index) != 3:
            continue
        for sign, limit in ((1, high), (-1, None if low is None else -low)):
            if limit is None:
                continue
            terms = {j: c * sign for j, c in zip(index, coef)}
            binary = [j for j in terms if (lo[j], hi[j]) == (0, 1)]
            if len(binary) != 1:
                continue
            y = binary[0]
            big = terms.pop(y)
            if sorted(terms.values()) != [-1, 1]:
                continue
            before = next(j for j, c in terms.items() if c == 1)
            after = next(j for j, c in terms.items() if c == -1)
            for value in (0, 1):
                pause = big * value - limit  # after >= before + pause
                if pause > 0:
                    sides = half.setdefault((y, before, after), {})
                    sides[value] = max(pause, sides.get(value, 0))
    pairs: dict[tuple[int, int], tuple[int, int]] = {}
    for (y, i, j), first in half.items():
        second = half.get((y, j, i))
        # Whatever y is, one of the two orders must be enforced.
        if i < j and second and set(first) | set(second) == {0, 1}:
            pairs[i, j] = min(first.values()), min(second.values())
    near: dict[int, set[int]] = {}
    for i, j in pairs:
        near.setdefault(i, set()).add(j)
        near.setdefault(j, set()).add(i)
    machines, covered = [], set()
    for i, j in sorted(pairs, key=lambda e: -len(near[e[0]] & near[e[1]])):
        if (i, j) in covered:
            continue
        clique = [i, j]
        for k in sorted(near[i] & near[j], key=lambda v: -len(near[v])):
            if all(k in near[c] for c in clique):
                clique.append(k)
        covered.update((a, b) for a in clique for b in clique)
        lengths = []
        for a in clique:
            pauses = [pairs[a, b][0] if a < b else pairs[b, a][1] for b in clique if b != a]
            lengths.append((a, min(pauses)))
        machines.append(lengths)
    return machines


class Routes:
    """Stops that vehicles visit from a common depot, which is number 0."""

    def __init__(self, arcs, orders):
        self.arcs = arcs  # variable -> (from, to)
        self.orders = orders  # (arc variable, u, v, pause): the arc forces v >= u + pause


def routes(rows, lo, hi) -> Routes | None:
    """Vehicle routes, read from rows of the Miller, Tucker and Zemlin kind.

        u_i - u_j + M x_ij <= M - p      (x_ij = 1: j comes at least p after i)
        sum_j x_ij = 1,  sum_i x_ij = 1  for every stop

    u may be a load, a time or a position. If p > 0 for every arc between two stops, no closed
    tour can avoid the depot, so the arcs form routes through it. CP-SAT gets this as a routing
    constraint. The rows above already imply it.
    """

    def binary(j):
        return lo[j] == 0 and hi[j] == 1

    found: dict[tuple[int, int, int], int] = {}  # (arc, u, v) -> pause
    degree = []
    for index, coef, low, high in rows:
        if low == high == 1 and len(index) > 1 and all(c == 1 for c in coef):
            if all(map(binary, index)):
                degree.append(index)
            continue
        if not 3 <= len(index) <= 4:
            continue
        for sign, limit in ((1, high), (-1, None if low is None else -low)):
            if limit is None:
                continue
            terms = {j: c * sign for j, c in zip(index, coef, strict=True)}
            ends = [j for j in terms if not binary(j)]
            if len(ends) != 2 or terms[ends[0]] != -terms[ends[1]]:
                continue
            first, second = sorted(ends, key=lambda j: -terms[j])
            scale = terms[first]
            for x in terms.keys() - set(ends):
                others = sum(min(0, c) for j, c in terms.items() if j not in (*ends, x))
                pause = terms[x] + others - limit  # scale * (second - first) >= pause
                if pause > 0:
                    key = x, first, second
                    found[key] = max(-(-pause // scale), found.get(key, 0))
    # Loads and times are separate chains of variables. Any of them can number the stops.
    parent: dict[int, int] = {}

    def root(v):
        while parent.setdefault(v, v) != v:
            v = parent[v]
        return v

    for _, first, second in found:
        parent[root(first)] = root(second)
    orders = [(*key, pause) for key, pause in found.items()]
    for chain in sorted({root(first) for _, first, _ in found}):
        order = {x: (u, v) for x, u, v, _ in orders if root(u) == chain}
        if len(order) == sum(root(u) == chain for _, u, _, _ in orders) >= 6:
            arcs = _circuits(order, degree)
            if arcs:
                return Routes(arcs, orders)
    return None


def _circuits(order, degree) -> dict[int, tuple[int, int]] | None:
    """Name the stops and check that every one is entered and left exactly once."""
    leaves: dict[int, int] = {}  # row -> the stop that all its arcs leave
    enters: dict[int, int] = {}
    for r, index in enumerate(degree):
        arcs = [order[x] for x in index if x in order]
        tails, heads = {a[0] for a in arcs}, {a[1] for a in arcs}
        if len(tails) == 1 and len(heads) > 1:
            leaves[r] = tails.pop()
        elif len(heads) == 1 and len(tails) > 1:
            enters[r] = heads.pop()
    stops = sorted({s for a in order.values() for s in a[:2]})
    if sorted(leaves.values()) != stops or sorted(enters.values()) != stops:
        return None
    number = {s: i + 1 for i, s in enumerate(stops)}
    start: dict[int, int] = {}
    end: dict[int, int] = {}
    for table, role in ((leaves, start), (enters, end)):
        for r, stop in table.items():
            for x in degree[r]:
                if x in role:
                    return None
                role[x] = number[stop]
    arcs = {}
    for x in start.keys() | end.keys():
        arc = start.get(x, 0), end.get(x, 0)
        if 0 not in arc and (x not in order or arc != (number[order[x][0]], number[order[x][1]])):
            return None  # two stops without an order between them could close a tour
        arcs[x] = arc
    if len(set(arcs.values())) != len(arcs):
        return None
    return arcs
