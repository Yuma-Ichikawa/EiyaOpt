"""Python functions as objectives, and what to cite."""

import math
import re
from pathlib import Path

import numpy as np
import pytest

from eiyaopt import cite, maximize, minimize
from eiyaopt.cli import main
from eiyaopt.engines.solvers import spatial
from eiyaopt.schema import Result


def valley(x):
    return np.sum(100 * (x[1:] - x[:-1] ** 2) ** 2 + (1 - x[:-1]) ** 2)


def waves(x):
    return sum(10 + v * v - 10 * math.cos(2 * math.pi * v) for v in x)


@pytest.mark.skipif(not spatial.available(), reason="needs the native kernels")
def test_numpy_functions_are_read_as_formulas():
    r = minimize(valley, [(-5, 5)] * 6)
    assert r.status == "optimal" and r.details["x"] == pytest.approx([1] * 6, abs=1e-4)
    r = maximize(lambda x: np.sin(x[0]) * x[0] - np.sqrt(x[1]), [(0, 20), (1, 4)])
    assert r.status == "optimal" and r.objective == pytest.approx(17.258905)
    r = minimize(lambda x: (x[0] - 2.4) ** 2 + np.exp(x[1]), [(None, None), (0, 1)], integers=[0])
    assert r.values == {"x0": 2, "x1": 0} and r.objective == pytest.approx(1.16)


def test_other_functions_are_sampled():
    r = minimize(waves, [(-5.12, 5.12)] * 4, time_limit=5, seed=1)
    assert r.status == "feasible" and r.engine == "sampling" and r.bound is None
    assert r.objective == pytest.approx(0, abs=1e-6)

    def bumpy(x):
        if x[0] > 3:
            raise ZeroDivisionError
        return abs(x[0] - 1.25) + (x[1] - 3) ** 2

    r = minimize(bumpy, [(-5, 5), (0, 9)], integers=[1], time_limit=5)
    assert r.values["x1"] == 3 and r.values["x0"] == pytest.approx(1.25, abs=1e-6)
    assert maximize(lambda x: -bumpy(x), [(-5, 5), (0, 9)], time_limit=1).objective <= 0


def test_functions_that_cannot_be_sampled():
    with pytest.raises(ValueError, match="finite limits"):
        minimize(waves, [(0, None)])
    with pytest.raises(ValueError, match="one pair"):
        minimize(waves, [])
    assert (
        minimize(lambda x: math.log(-1 - abs(x[0])), [(0, 1)], time_limit=0.2).status == "limit"
    )


def test_citations(capsys):
    assert main(["cite"]) == 0
    keys = re.findall(r"@\w+\{(\w+),", capsys.readouterr().out)
    assert keys == ["ichikawa2026eiyaopt", "ichikawa2025optimization", "ichikawa2024controlling",
                    "ichikawa2025continuous"]  # fmt: skip
    assert "Quasi" not in cite(Result(status="optimal", engine="highs"))
    assert "Quasi" in cite(Result(status="feasible", engine="qubo"))
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf8")
    assert all(entry in readme for entry in cite().strip().split("\n\n"))
