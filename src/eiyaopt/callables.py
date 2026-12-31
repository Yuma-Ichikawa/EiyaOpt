"""Optimize a Python function: ``minimize(f, [(-5, 5), (0, 3)])``.

The function is first called with decisions instead of numbers. If it only calculates, with
operators, NumPy or the functions of this package, that yields its formula, and the answer is
proven. A function that looks inside its arguments, calls a simulation or uses ``math`` stays a
black box. It is then sampled, and the result says that nothing is proven.
"""

from __future__ import annotations

import contextlib
import math
from collections.abc import Callable, Sequence
from time import perf_counter

import numpy as np

from .expressions import Expr
from .model import Model
from .schema import Result

_FAILED = 1e300  # value of a point at which the function fails


def minimize(
    function: Callable,
    bounds: Sequence[tuple[float | None, float | None]],
    *,
    integers: Sequence[int] = (),
    time_limit: float = 10,
    seed: int = 0,
    **options,
) -> Result:
    """The smallest value of function(x), where x is an array with one entry per bound.

    integers lists the positions that must be whole numbers. The entries are called x0, x1 and
    so on in the result, and ``result.details["x"]`` holds them as a list.
    """
    return _optimize("min", function, bounds, integers, time_limit, seed, options)


def maximize(function, bounds, *, integers=(), time_limit=10, seed=0, **options) -> Result:
    """The largest value of function(x). See minimize."""
    return _optimize("max", function, bounds, integers, time_limit, seed, options)


def _optimize(sense, function, bounds, integers, time_limit, seed, options) -> Result:
    if not bounds or not all(-len(bounds) <= i < len(bounds) for i in integers):
        raise ValueError("Give one pair of limits per argument, and valid integer positions")
    whole = {i % len(bounds) for i in integers}
    model = _formula(sense, function, bounds, whole)
    if model is not None:
        r = model.solve(time_limit=time_limit, seed=seed, **options)
    else:
        r = _Sampling(sense, function, bounds, whole, time_limit, seed).run()
    if r.values:
        r.details["x"] = [r.values[f"x{i}"] for i in range(len(bounds))]
    return r


def _formula(sense, function, bounds, whole) -> Model | None:
    model = Model(getattr(function, "__name__", "function").strip("<>") or "function")
    x = np.empty(len(bounds), dtype=object)
    for i, (low, high) in enumerate(bounds):
        x[i] = model.var(f"x{i}", "integer" if i in whole else "continuous", lb=low, ub=high)
    # Whatever goes wrong here only means that the function is not a formula.
    with contextlib.suppress(Exception):
        value = function(x)
        value = value.item() if isinstance(value, np.ndarray) and value.size == 1 else value
        if isinstance(value, Expr):
            model.maximize(value) if sense == "max" else model.minimize(value)
            model.problem()
            return model
    return None


class _Sampling:
    """Differential evolution with adaptive steps (after SHADE, Tanabe and Fukunaga, 2013),
    a local search from the best point, and larger populations after every stop."""

    def __init__(self, sense, function, bounds, whole, time_limit, seed):
        if any(b is None or not math.isfinite(b) for pair in bounds for b in pair):
            raise ValueError("A function that is not a formula needs finite limits")
        self.sign = 1.0 if sense == "min" else -1.0
        self.function = function
        self.low, self.high = (np.array(side, float) for side in zip(*bounds, strict=True))
        self.whole = np.array([i in whole for i in range(len(bounds))])
        self.start = perf_counter()
        self.deadline = self.start + time_limit
        self.random = np.random.default_rng(seed)
        self.best, self.value, self.count = None, math.inf, 0
        self.trace: list[dict] = []

    def late(self) -> bool:
        return perf_counter() > self.deadline

    def __call__(self, x) -> float:
        x = np.clip(np.where(self.whole, np.round(x), x), self.low, self.high)
        self.count += 1
        try:
            value = self.sign * float(self.function(x.copy()))
        except (ArithmeticError, ValueError):
            return _FAILED
        if not math.isfinite(value):
            return _FAILED
        if value < self.value:
            self.best, self.value = x, value
            self.trace.append(
                {"t": round(perf_counter() - self.start, 4), "objective": self.sign * value,
                 "bound": None, "gap": None, "source": "sampling"}
            )  # fmt: skip
        return value

    def evolve(self, size: int):
        n, random = len(self.low), self.random
        cells = np.array([random.permutation(size) for _ in range(n)]).T
        x = self.low + (cells + random.random((size, n))) / size * (self.high - self.low)
        if self.best is not None:
            x[0] = self.best
        value = np.array([self(p) for p in x])
        steps, rates, slot = np.full(20, 0.5), np.full(20, 0.5), 0
        quiet = 0
        while not self.late() and quiet < 30 + n:
            before = value.min()
            pick = random.integers(20, size=size)
            step = np.clip(steps[pick] + 0.1 * random.standard_cauchy(size), 0.05, 1.0)
            rate = np.clip(random.normal(rates[pick], 0.1), 0, 1)
            leaders = np.argsort(value)[: max(2, size // 8)]
            best = x[random.choice(leaders, size)]
            a, b = x[random.integers(size, size=size)], x[random.integers(size, size=size)]
            trial = x + step[:, None] * (best - x + a - b)
            cross = random.random((size, n)) < rate[:, None]
            cross[np.arange(size), random.integers(n, size=size)] = True
            trial = np.where(cross, trial, x)
            trial = np.where(trial < self.low, (x + self.low) / 2, trial)
            trial = np.where(trial > self.high, (x + self.high) / 2, trial)
            gain = np.zeros(size)
            for i in range(size):
                if self.late():
                    break
                v = self(trial[i])
                if v <= value[i]:
                    gain[i], x[i], value[i] = value[i] - v, trial[i], v
            if (won := gain > 0).any():
                share = gain[won] / gain[won].sum()
                steps[slot] = (share @ step[won] ** 2) / (share @ step[won])
                rates[slot] = share @ rate[won]
                slot = (slot + 1) % 20
            gone = before - value.min()
            quiet = 0 if gone > 1e-9 * max(1.0, abs(before)) else quiet + 1
            if np.ptp(value) <= 1e-13 * max(1.0, abs(value.min())):
                break

    def refine(self):
        """Local search in the continuous arguments."""
        from scipy.optimize import minimize as local

        free = np.flatnonzero(~self.whole & (self.high > self.low))
        if self.best is None or not len(free):
            return

        def along(part):
            if self.late():
                raise TimeoutError
            x = base.copy()
            x[free] = part
            return self(x)

        limits = list(zip(self.low[free], self.high[free], strict=True))
        for method, extra in (
            ("L-BFGS-B", {}),
            ("Nelder-Mead", {"xatol": 1e-10, "fatol": 1e-13}),
        ):
            base = self.best.copy()
            with contextlib.suppress(TimeoutError):
                local(along, base[free], method=method, bounds=limits,
                      options={"maxiter": 400 * len(free), **extra})  # fmt: skip

    def run(self) -> Result:
        size, stale = min(200, 20 + 8 * len(self.low)), 0
        while not self.late() and stale < 3:
            before = self.value
            self.evolve(size)
            self.refine()
            gone = before - self.value
            stale = 0 if gone > 1e-9 * max(1.0, abs(self.value)) else stale + 1
            size = min(2000, 2 * size)
        details = {"trace": self.trace, "evaluations": self.count, "black_box": True}
        elapsed = perf_counter() - self.start
        if self.best is None:
            return Result(engine="sampling", status="limit", details=details, elapsed=elapsed,
                          message="The function failed at every point that was tried")  # fmt: skip
        values = {
            f"x{i}": int(v) if w else float(v)
            for i, (v, w) in enumerate(zip(self.best, self.whole, strict=True))
        }
        return Result(
            engine="sampling", status="feasible", objective=self.sign * self.value, values=values,
            elapsed=elapsed, details=details,
            message="Found a good solution by sampling. Nothing is proven, because the function "
            "cannot be read as a formula",
        )  # fmt: skip
