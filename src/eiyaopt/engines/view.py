"""What a picture of the running search needs, sent a few times per second.

These messages describe real states: nodes of a branch and cut tree with their bounds, and the
relaxed variables of quasi-quantum annealing. They never influence the search.
"""

from __future__ import annotations

import threading
from time import perf_counter

import numpy as np

OPEN, BRANCHED, CUT_OFF, SOLUTION = range(4)
_EVERY = 0.08  # seconds between messages
_NODES = 250  # per message; a picture cannot show more
_POINTS = 720


class Tree:
    """Nodes as [number, parent, depth, bound, state], in units of the original objective."""

    def __init__(self, send, start: float):
        self.send, self.start = send, start
        self.lock = threading.Lock()
        self.waiting: dict[int, list] = {}
        self.known: set[int] = set()
        self.stats: dict[str, float] = {}
        self.focus = None
        self.last = 0.0

    def restart(self):
        """Another version of the model is searched from now on, with a tree of its own."""
        self.waiting, self.known, self.focus = {}, set(), None
        self.send({"kind": "tree", "restart": True, "nodes": [], "focus": None})

    def node(self, number: int, parent: int, depth: int, bound: float, state: int):
        if number in self.waiting:
            self.waiting[number][3:] = [bound, state]
            return
        # Without its parent a node has no place in the picture.
        placed = parent == 0 or parent in self.known
        if number in self.known or placed and len(self.waiting) < _NODES:
            self.waiting[number] = [number, parent, depth, bound, state]
            self.known.add(number)

    def flush(self, force: bool = False):
        now = perf_counter()
        if not force and now - self.last < _EVERY:
            return
        self.last = now
        nodes, self.waiting = list(self.waiting.values()), {}
        self.send({
            "kind": "tree", "t": round(now - self.start, 3), "nodes": nodes,
            "focus": self.focus, **self.stats,
        })  # fmt: skip


class Population:
    """Variables between 0 and 1, for models with more variables than a picture can show a
    fixed sample of them."""

    def __init__(self, send, start: float, size: int):
        self.send, self.start = send, start
        few = size <= _POINTS
        self.index = np.arange(size) if few else np.linspace(0, size - 1, _POINTS).astype(int)
        self.last = 0.0

    def show(self, x, source: str, *, force: bool = False, **more):
        now = perf_counter()
        if not force and now - self.last < _EVERY:
            return
        self.last = now
        self.send({
            "kind": "population", "t": round(now - self.start, 3), "source": source,
            "index": self.index.tolist(),
            "x": np.round(np.asarray(x, float)[self.index], 3).tolist(), **more,
        })  # fmt: skip

    def due(self) -> bool:
        return perf_counter() - self.last >= _EVERY
