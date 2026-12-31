"""The board of the race: the best solution, the best bound, and who found them."""

from __future__ import annotations

import math
import threading
from time import perf_counter

import numpy as np

from ...matrix import Matrix

_TRACE = 400


class Board:
    def __init__(self, m: Matrix, relative_gap: float, start: float, emit=None):
        self.m, self.relative_gap, self.start, self.emit = m, relative_gap, start, emit
        self.lock = threading.RLock()
        self.stop = threading.Event()
        self.halt = np.zeros(1, np.uint8)  # the same signal for compiled code
        self.improved = threading.Condition(self.lock)
        self.best: np.ndarray | None = None
        self.value = math.inf  # minimization units, offset included
        self.bound = -math.inf
        self.by: dict[str, str] = {}
        self.wins: dict[str, int] = {}
        self.proof: str | None = None
        self.trace: list[dict] = []
        self.pool: list[np.ndarray] = []
        self.relaxed: np.ndarray | None = None  # solution of the linear relaxation
        self.errors: list[str] = []
        self.rigorous = False  # the proof holds in spite of rounding errors
        self.nodes: int | None = None
        self._stoppers: list = []

    def incumbent(self):
        with self.lock:
            return self.best

    def gap(self) -> float:
        if self.best is None or not math.isfinite(self.bound):
            return math.inf
        difference = max(0.0, self.value - self.bound)
        return difference / max(abs(self.value), 1e-10) if difference else 0.0

    def _settled(self) -> bool:
        """Whether the bound meets the best solution. Callers then finish without the lock,
        since stopping a member calls into a library that may hold locks of its own."""
        if self.best is None:
            return False
        difference = self.value - self.bound
        rounding = max(1e-9, 1e-9 * abs(self.value))
        if difference <= rounding:
            self.proof = self.proof or "optimal"
        return difference <= max(rounding, self.relative_gap * abs(self.value))

    def finish(self):
        self.halt[0] = 1
        self.stop.set()
        with self.lock:
            stoppers, self._stoppers = self._stoppers, []
            self.improved.notify_all()
        for call in stoppers:
            call()

    def on_stop(self, call):
        with self.lock:
            self._stoppers.append(call)
        if self.stop.is_set():
            call()

        def release():
            with self.lock:
                if call in self._stoppers:
                    self._stoppers.remove(call)

        return release

    def _record(self, who):
        sign = self.m.sign
        point = {
            "t": round(perf_counter() - self.start, 4),
            "objective": None if self.best is None else sign * self.value,
            "bound": sign * self.bound if math.isfinite(self.bound) else None,
            "gap": self.gap() if math.isfinite(self.gap()) else None,
            "source": who,
        }
        self.trace.append(point)
        if len(self.trace) > _TRACE:
            del self.trace[1:-1:2]
        if self.emit:
            self.emit(point)

    def offer(self, x, who: str) -> bool:
        value = self.m.sign * self.m.objective(np.asarray(x, float))
        if value >= self.value - 1e-9 * max(1.0, abs(self.value)) and self.best is not None:
            return False
        x = self.m.clean(x)
        if x is None:
            return False
        value = self.m.sign * self.m.objective(x)
        with self.lock:
            if self.best is not None and value >= self.value:
                return False
            self.best, self.value = x, value
            self.by["incumbent"] = who
            self.wins[who] = self.wins.get(who, 0) + 1
            self.pool = [x, *self.pool][:8]
            self._record(who)
            settled = self._settled()
            self.improved.notify_all()
        if settled:
            self.finish()
        return True

    def push_bound(self, value: float, who: str):
        if not math.isfinite(value):
            return
        value = self.m.tighten(value)
        with self.lock:
            if value <= self.bound + 1e-12 * max(1.0, abs(self.bound)):
                return
            shown = self.bound
            self.bound = value
            self.by["bound"] = who
            # Bounds arrive in tiny steps. Record the ones a person could see.
            if not math.isfinite(shown) or abs(value - shown) > 1e-4 * max(1.0, abs(value)):
                self._record(who)
            settled = self._settled()
        if settled:
            self.finish()

    def certify(self, bound: float, who: str):
        """A completed tree search. Allow the solver's own feasibility tolerance."""
        self.push_bound(bound, who)
        with self.lock:
            if self.best is not None and self.value - bound <= 1e-6 * max(1.0, abs(self.value)):
                self.proof = self.proof or "optimal"
                self.by["bound"] = who
        self.finish()

    def infeasible(self, who: str):
        with self.lock:
            if self.best is None:
                self.proof = "infeasible"
                self.by["bound"] = who
        self.finish()
