"""Optional GPU search with PyTorch: NVIDIA (CUDA) or Apple silicon (Metal).

The algorithm is Parallel Quasi-Quantum Annealing: many relaxed copies of the problem follow the
gradient together while a penalty first keeps them undecided and then drives each variable to 0
or 1 (Y. Ichikawa and Y. Arai, "Optimization by Parallel Quasi-Quantum Annealing with
Gradient-Based Sampling", arXiv:2409.02135). One step is a matrix product, which is what GPUs do best.
The copies are starting points. The native tabu and constraint searches finish them on the CPU.
"""

from __future__ import annotations

import importlib.util
import os
import threading
from functools import cache
from time import perf_counter

import numpy as np

_BUSY = threading.Lock()  # one search at a time owns the device


@cache
def device() -> str | None:
    """'cuda', 'mps' or None. Importing PyTorch is slow, so ask only when it can pay off."""
    wish = os.getenv("EIYAOPT_GPU", "auto").lower()
    if wish in ("0", "off", "none", "cpu") or importlib.util.find_spec("torch") is None:
        return None
    import torch

    if torch.cuda.is_available():
        return "cuda"
    if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
        return "mps"
    return None


def describe() -> dict:
    """What the user sees in `eiyaopt gpu` and the Studio."""
    kind = device()
    if kind is None:
        installed = importlib.util.find_spec("torch") is not None
        return {"device": None, "torch": installed, "name": None}
    import torch

    from .engines import cuopt

    name = torch.cuda.get_device_name(0) if kind == "cuda" else "Apple GPU"
    out = {"device": kind, "torch": True, "name": name, "version": torch.__version__}
    return out | {"cuopt": cuopt.available()}


class Annealer:
    """Relaxed copies for min c'x + x'Qx/2 + penalties of rows l <= Ax <= u, x binary."""

    def __init__(self, linear, quadratic=None, rows=None, *, copies=None, seed=0):
        import torch

        self.torch, self.kind = torch, device() or "cpu"
        self.n = len(linear)
        if copies is None:
            copies = {"cuda": 1024, "mps": 256}.get(self.kind, 64)
            copies = max(16, min(copies, 40_000_000 // max(1, self.n)))
        self.copies = copies
        self.rng = torch.Generator(device="cpu").manual_seed(seed)
        # Divide by the typical force on a variable, so that one schedule fits every model.
        # Independent terms add up like a random walk, hence the Euclidean norm.
        spread = np.asarray(linear, float) ** 2 / 4
        if quadratic is not None:
            spread = spread + np.asarray(quadratic.multiply(quadratic).sum(axis=1)).ravel() / 4
        spread = np.sqrt(spread)
        self.scale = float(np.median(spread[spread > 0])) if (spread > 0).any() else 1.0
        self.c = self._tensor(np.asarray(linear) / self.scale)
        self.q = None if quadratic is None else self._matrix(quadratic / self.scale)
        self.a = None
        if rows is not None and rows[0].shape[0]:
            a, low, high = rows
            size = np.maximum(np.sqrt(np.asarray(a.multiply(a).sum(axis=1)).ravel()), 1e-12)
            a = a.multiply(1 / size[:, None]).tocsr()
            self.a, self.at = self._matrix(a), self._matrix(a.T.tocsr())
            big = 1e30
            self.low = self._tensor(np.clip(low / size, -big, big))[:, None]
            self.high = self._tensor(np.clip(high / size, -big, big))[:, None]

    def _tensor(self, x):
        return self.torch.tensor(np.asarray(x, np.float32), device=self.kind)

    def _matrix(self, a):
        """Dense where it fits, since dense products are far faster on a GPU."""
        cells = a.shape[0] * a.shape[1]
        if self.kind == "mps" or cells <= 4e8 and a.nnz > 0.01 * cells:
            if cells > 4e8:
                raise MemoryError("matrix is too large for this GPU")
            return self._tensor(a.toarray())
        a = a.tocsr()
        return self.torch.sparse_csr_tensor(
            self.torch.tensor(a.indptr, dtype=self.torch.int64),
            self.torch.tensor(a.indices, dtype=self.torch.int64),
            self.torch.tensor(a.data.astype(np.float32)),
            size=a.shape,
            device=self.kind,
        )

    def run(self, steps: int, stop=None, *, start=None, rate=0.1, heat=0.03, first_level=-0.5):
        """Anneal once. Return binary points as rows of a uint8 array, unsorted."""
        torch = self.torch
        with torch.no_grad(), _BUSY:
            x = torch.rand((self.n, self.copies), generator=self.rng).to(self.kind)
            if start is not None:
                keep = self.copies // 4
                known = self._tensor(start)[:, None]
                x[:, :keep] = 0.75 * known + 0.25 * x[:, :keep]
            first, second = torch.zeros_like(x), torch.zeros_like(x)
            force = None if self.a is None else torch.ones_like(self.low)
            for t in range(1, steps + 1):
                # The entropy-like term changes sign: spread out first, then decide.
                level = first_level + (0.1 - first_level) * t / steps
                gradient = self.c[:, None] - level * 8 * (x - 0.5)
                if self.q is not None:
                    gradient = gradient + self.q @ x
                if self.a is not None:
                    activity = self.a @ x
                    excess = torch.relu(activity - self.high) - torch.relu(self.low - activity)
                    gradient = gradient + self.at @ (force * torch.sign(excess) + 4 * excess)
                    if t % 25 == 0:
                        broken = (excess.abs() > 1e-4).float().mean(dim=1, keepdim=True)
                        force = force * (1 + 0.3 * broken)
                first.lerp_(gradient, 0.1)
                second.lerp_(gradient * gradient, 0.01)
                fade1, fade2 = 1 - 0.9**t, 1 - 0.99**t
                x -= rate * (first / fade1) / ((second / fade2).sqrt() + 1e-6)
                if heat:
                    x += heat * torch.randn_like(x)
                x.clamp_(0, 1)
                if t % 50 == 0 and stop is not None and stop():
                    break
            return (x > 0.5).to(torch.uint8).T.cpu().numpy()


def benchmark(n: int = 2000, seconds: float = 3) -> dict:
    """A quick, honest number: relaxed updates per second on a dense problem."""
    from scipy.sparse import csr_matrix

    rng = np.random.default_rng(0)
    q = np.triu(rng.choice([-1.0, 1.0], (n, n)), 1)
    annealer = Annealer(np.zeros(n), csr_matrix(q + q.T))
    annealer.run(20)
    start, steps = perf_counter(), 0
    while perf_counter() - start < seconds:
        annealer.run(100)
        steps += 100
    rate = steps * n * annealer.copies / (perf_counter() - start)
    return {**describe(), "copies": annealer.copies, "updates_per_second": rate}
