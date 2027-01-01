"""How short can a round trip be? A linear program over edges, for symmetric costs.

Every city has two edges, and any group of cities is entered at least twice (Dantzig, Fulkerson
and Johnson, 1954). Groups that break this are found on the way, as are simple 2-matching
inequalities (Edmonds, 1965). The program starts with the short edges and prices the others. What
it proves is used twice: as a bound, and to remove all edges that no better trip can contain.
What is left is searched by branching on edges, which takes few nodes, since the bound is close.
"""

from __future__ import annotations

import heapq
import math
from time import perf_counter

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, maximum_flow

from ..solvers import highs

_EPS = 1e-6


class Edges:
    def __init__(self, cost: np.ndarray, tour: np.ndarray, near: int = 8):
        import highspy as h

        self.n, self.cost = len(cost), cost
        self.s = s = highs.new_solver()
        s.setOptionValue("threads", 1)
        s.setOptionValue("solver", "simplex")
        self.inf = h.kHighsInf
        self.pairs: list[tuple[int, int]] = []
        self.at: dict[tuple[int, int], int] = {}
        for _ in range(self.n):
            s.addRow(2.0, 2.0, 0, np.array([], np.int32), np.array([], float))
        # Cuts: a group of cities, its teeth (edges that leave it), and the right-hand side.
        self.groups: list[np.ndarray] = []
        self.teeth: list[list[tuple[int, int]]] = []
        self.known: set[bytes] = set()
        self.fixed: dict[int, int] = {}
        order = np.argsort(cost + np.diag(np.full(self.n, np.inf)), axis=1)[
            :, : min(near, self.n - 1)
        ]
        wanted = {(min(i, int(j)), max(i, int(j))) for i in range(self.n) for j in order[i]}
        wanted |= {
            (min(a, b), max(a, b))
            for a, b in zip(tour.tolist(), np.roll(tour, -1).tolist(), strict=True)
        }
        self.add_edges(sorted(wanted))
        self.value = -math.inf
        self.x = np.zeros(0)

    def add_edges(self, edges):
        for i, j in edges:
            if (i, j) in self.at:
                continue
            rows, data = [i, j], [1.0, 1.0]
            for c, (inside, teeth) in enumerate(zip(self.groups, self.teeth, strict=True)):
                a = float(inside[i] and inside[j]) + float((i, j) in teeth)
                if a:
                    rows.append(self.n + c)
                    data.append(a)
            self.at[i, j] = len(self.pairs)
            self.pairs.append((i, j))
            self.s.addCol(
                float(self.cost[i, j]),
                0.0,
                1.0,
                len(rows),
                np.array(rows, np.int32),
                np.array(data),
            )

    def add_cut(self, inside: np.ndarray, teeth: list[tuple[int, int]]) -> bool:
        if not teeth and 2 * inside.sum() > self.n:
            inside = ~inside
        key = np.packbits(inside).tobytes() + repr(sorted(teeth)).encode()
        if key in self.known:
            return False
        self.known.add(key)
        ends = np.array(self.pairs)
        both = inside[ends[:, 0]] & inside[ends[:, 1]]
        row = both.astype(float)
        for e in teeth:
            if e in self.at:
                row[self.at[e]] += 1
        used = np.flatnonzero(row).astype(np.int32)
        most = inside.sum() + (len(teeth) - 1) // 2 if teeth else inside.sum() - 1
        self.groups.append(inside)
        self.teeth.append(teeth)
        self.s.addRow(-self.inf, float(most), len(used), used, row[used])
        return True

    def solve(self, seconds: float) -> bool:
        import highspy as h

        self.s.setOptionValue("time_limit", self.s.getRunTime() + max(0.01, seconds))
        self.s.run()
        if self.s.getModelStatus() != h.HighsModelStatus.kOptimal:
            return False
        solution = self.s.getSolution()
        self.x = np.array(solution.col_value)
        self.prices = np.array(solution.row_dual)
        self.value = self.s.getInfo().objective_function_value
        return True

    def reduced(self) -> np.ndarray:
        """Reduced costs of all edges, known to the program or not."""
        pi, mu = self.prices[: self.n], self.prices[self.n :]
        out = self.cost - pi[:, None] - pi[None, :]
        used = np.flatnonzero(mu)
        if used.size:
            inside = np.array([self.groups[c] for c in used], float)
            out = out - inside.T @ (mu[used, None] * inside)
            for c in used:
                for i, j in self.teeth[c]:
                    out[i, j] -= mu[c]
                    out[j, i] -= mu[c]
        np.fill_diagonal(out, np.inf)
        return out

    def missing(self, candidates: np.ndarray) -> list[tuple[int, int]]:
        """Candidates that the program does not know and that could lower its value."""
        if not len(candidates):
            return []
        i, j = candidates.T
        cost = self.cost[i, j] - self.prices[i] - self.prices[j]
        mu = self.prices[self.n :]
        for c in np.flatnonzero(mu):
            inside = self.groups[c]
            cost = cost - mu[c] * (inside[i] & inside[j])
        worst = np.argsort(cost)[: 2 * self.n]
        return [tuple(map(int, candidates[k])) for k in worst if cost[k] < -1e-7]

    def limit(self, fixed: dict[int, int]):
        """Fix some edges to 0 or 1 and free all others."""
        for k in [k for k in self.fixed if k not in fixed]:
            self.s.changeColBounds(k, 0.0, 1.0)
            del self.fixed[k]
        for k, v in fixed.items():
            if self.fixed.get(k) != v:
                self.s.changeColBounds(k, float(v), float(v))
                self.fixed[k] = v

    def choose(self, room: float) -> int:
        """The fractional edge whose decision raises the value most, by trying both ways."""
        import highspy as h

        s, part = self.s, np.flatnonzero((self.x > _EPS) & (self.x < 1 - _EPS))
        some = part[np.argsort(np.abs(self.x[part] - 0.5))[:8]]
        best, most = int(some[0]), -1.0
        basis, value = s.getBasis(), self.value
        s.setOptionValue("simplex_iteration_limit", 100)
        for k in map(int, some):
            gains = []
            for side in (0.0, 1.0):
                s.changeColBounds(k, side, side)
                s.run()
                closed = s.getModelStatus() == h.HighsModelStatus.kInfeasible
                now = value + room if closed else s.getInfo().objective_function_value
                gains.append(max(1e-6, min(room, now - value)))
                s.changeColBounds(k, 0.0, 1.0)
                s.setBasis(basis)
            if gains[0] * gains[1] > most:
                best, most = k, gains[0] * gains[1]
        s.setOptionValue("simplex_iteration_limit", 2**31 - 1)
        return best

    def trip(self) -> np.ndarray:
        """The cities in order, if the point is a round trip."""
        near: dict[int, list[int]] = {}
        for k in np.flatnonzero(self.x > 0.5):
            i, j = self.pairs[k]
            near.setdefault(i, []).append(j)
            near.setdefault(j, []).append(i)
        order, last = [0], -1
        while len(order) < self.n:
            a, b = near[order[-1]]
            last, step = order[-1], b if a == last else a
            order.append(step)
        return np.array(order)

    def bound(self, reduced: np.ndarray) -> float:
        """A bound for all trips, also those with edges that the program does not know yet."""
        upper = np.triu(reduced, 1)
        missing = upper[upper < 0].sum()
        known = sum(min(0.0, reduced[i, j]) for i, j in self.pairs)
        return self.value + float(missing) - float(known)

    def separate(self) -> int:
        """Add inequalities that the current point breaks."""
        ends, x, n = np.array(self.pairs), self.x, self.n
        found = 0

        def components(mask):
            i, j = ends[mask].T
            return connected_components(
                csr_matrix((np.ones(len(i)), (i, j)), (n, n)), directed=False
            )

        def cut_value(inside):
            return float(x[inside[ends[:, 0]] != inside[ends[:, 1]]].sum())

        count, label = components(x > _EPS)
        if count > 1:
            for c in range(count if count > 2 else 1):
                found += self.add_cut(label == c, [])
            return found
        for level in (0.999, 0.9, 0.75, 0.6, 0.45, 0.3, 0.15):
            count, label = components(x > level)
            sizes = np.bincount(label, minlength=count)
            for c in np.flatnonzero((sizes > 2) & (sizes < n - 2)):
                inside = label == c
                if cut_value(inside) < 2 - 1e-4:
                    found += self.add_cut(inside, [])
        found += self._matchings(ends, x)
        if not found:
            found += self._minimum_cuts(ends, x)
        return found

    def _matchings(self, ends, x) -> int:
        """Odd groups of fractional edges whose full edges stick out."""
        n, found = self.n, 0
        for low in (_EPS, 0.05, 0.2, 0.3):
            part = (x > low) & (x < 1 - low)
            if not part.any():
                break
            i, j = ends[part].T
            count, label = connected_components(
                csr_matrix((np.ones(len(i)), (i, j)), (n, n)), directed=False
            )
            sizes = np.bincount(label, minlength=count)
            full = np.flatnonzero(x >= 1 - low)
            for c in np.flatnonzero((sizes > 2) & (sizes < n - 2)):
                inside = label == c
                out = [e for e in full if inside[ends[e, 0]] != inside[ends[e, 1]]]
                tips: dict[int, list] = {}
                for e in out:
                    a, b = ends[e]
                    tips.setdefault(int(b if inside[a] else a), []).append(e)
                inside = inside.copy()
                teeth = []
                for tip, edges in tips.items():  # teeth must not touch each other
                    if len(edges) == 1:
                        teeth.append(tuple(map(int, ends[edges[0]])))
                    else:
                        inside[tip] = True
                roots = [a if inside[a] else b for a, b in teeth]
                if len(teeth) % 2 == 0 or len(teeth) < 3 or len(set(roots)) < len(roots):
                    continue
                teeth = [t for t in teeth if inside[t[0]] != inside[t[1]]]
                if len(teeth) % 2 == 0 or len(teeth) < 3:
                    continue
                total = float(x[inside[ends[:, 0]] & inside[ends[:, 1]]].sum())
                total += sum(float(x[self.at[t]]) for t in teeth)
                if total > inside.sum() + (len(teeth) - 1) // 2 + 1e-4:
                    found += self.add_cut(inside, teeth)
        return found

    def _minimum_cuts(self, ends, x) -> int:
        """Exact: groups that are entered less than twice, by maximum flows."""
        n = self.n
        # Cities joined by a full edge stay together in some smallest cut.
        full = ends[x > 1 - 1e-7]
        count, label = connected_components(
            csr_matrix((np.ones(len(full)), (full[:, 0], full[:, 1])), (n, n)), directed=False
        )
        if count < 2:
            return 0
        a, b = label[ends[:, 0]], label[ends[:, 1]]
        keep = (a != b) & (x > _EPS)
        flow = np.rint(x[keep] * 1e7).astype(np.int32)
        graph = csr_matrix(
            (np.r_[flow, flow], (np.r_[a[keep], b[keep]], np.r_[b[keep], a[keep]])),
            (count, count),
        )
        graph.sum_duplicates()
        graph = graph.astype(np.int32)
        found, settled = 0, np.zeros(count, bool)
        settled[0] = True
        for t in range(1, count):
            if settled[t]:
                continue
            result = maximum_flow(graph, 0, t)
            if result.flow_value < 2e7 - 2e3:
                rest = graph - result.flow
                rest.data = np.maximum(rest.data, 0)
                rest.eliminate_zeros()
                reach = np.zeros(count, bool)
                stack = [0]
                reach[0] = True
                while stack:
                    v = stack.pop()
                    for w in rest.indices[rest.indptr[v] : rest.indptr[v + 1]]:
                        if not reach[w]:
                            reach[w] = True
                            stack.append(int(w))
                found += self.add_cut(reach[label], [])
                settled |= ~reach
                if found >= 20:
                    break
            settled[t] = True
        return found


def tighten(cost: np.ndarray, tour: np.ndarray, length: float, deadline: float, tell=None):
    """The bound, and for each pair the least length of a trip that uses it."""
    lp = Edges(cost.astype(float), tour)
    best, through, still = -math.inf, None, 0
    while perf_counter() < deadline and lp.solve(deadline - perf_counter()):
        reduced = lp.reduced()
        low = lp.bound(reduced)
        if low > best + 1e-9:
            still = still + 1 if low < best + 0.02 * max(1e-9, length - best) else 0
            best, through = low, low + np.maximum(0.0, reduced)
            if tell:
                tell(low)
        else:
            still += 1
        if math.ceil(best - 1e-6) >= length:
            break
        new = np.array(
            [
                e
                for e in np.argwhere(np.triu(reduced, 1) < -1e-7).tolist()
                if tuple(e) not in lp.at
            ]
        )
        if len(new):
            worst = np.argsort(reduced[new[:, 0], new[:, 1]])[: 20 * lp.n]
            lp.add_edges([tuple(map(int, new[k])) for k in worst])
            continue
        if not lp.separate() or still > 25:
            break
    return best, through, lp


def branch(
    lp: Edges, through: np.ndarray, best, deadline: float, tell, offer
) -> tuple[float, bool]:
    """Decide edges until no shorter trip is possible. Returns the bound and whether it is final.

    best() is the length of the best trip, which others may improve at the same time.
    """
    unknown = np.argwhere(np.triu(through <= best() - 1 + 1e-6, 1))
    unknown = (
        unknown[[tuple(e) not in lp.at for e in unknown.tolist()]] if len(unknown) else unknown
    )
    price = np.array([through[e] for e in lp.pairs])
    heap, count = [(lp.value, 0, ())], 0
    while heap:
        low, _, decided = heapq.heappop(heap)
        tell(low)
        if math.ceil(low - 1e-6) >= best():
            return best(), True
        if perf_counter() > deadline:
            return low, False
        fixed = {int(k): 0 for k in np.flatnonzero(price > best() - 1 + 1e-6)}
        lp.limit(fixed | dict(decided))
        open_ = True
        for turn in range(40):
            if not lp.solve(max(0.05, deadline - perf_counter())):
                if perf_counter() > deadline:
                    return low, False
                open_ = False  # the decisions exclude each other
                break
            new = lp.missing(unknown)
            if new:
                lp.add_edges(new)
                price = np.append(price, [through[e] for e in new])
                gone = set(new)
                unknown = unknown[[tuple(e) not in gone for e in unknown.tolist()]]
                continue
            if math.ceil(lp.value - 1e-6) >= best():
                open_ = False
                break
            if turn > 12 or not lp.separate():
                break
        if not open_:
            continue
        value = max(low, lp.value)
        if not ((lp.x > _EPS) & (lp.x < 1 - _EPS)).any():
            if not lp.separate():  # one round trip
                offer(lp.trip())
                continue
            count += 1
            heapq.heappush(heap, (value, count, decided))
            continue
        k = lp.choose(best() - value)
        for side in (1, 0):
            count += 1
            heapq.heappush(heap, (value, count, (*decided, (k, side))))
    return best(), True
