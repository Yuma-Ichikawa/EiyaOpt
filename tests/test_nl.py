"""The nl format, against models written by hand, and the AMPL calling convention."""

import math

import pytest

from eiyaopt import solve
from eiyaopt.ampl import loads
from eiyaopt.cli import main
from eiyaopt.engines.solvers import spatial

# minimize (x0 - 1)^2 + exp(x1) + 2 x2 with x0 x1 >= 1, x0 + x2 = 3 (a range on x1), x2 integer
MODEL = """g3 1 1 0\t# problem small
 3 2 1 0 1\t# vars, constraints, objectives, ranges, eqns
 1 1\t# nonlinear constraints, objectives
 0 0\t# network constraints
 2 2 2\t# nonlinear vars in constraints, objectives, both
 0 0 0 1\t# linear network variables; functions; arith, flags
 0 1 0 0 0\t# discrete variables: binary, integer, nonlinear (b,c,o)
 4 3\t# nonzeros in Jacobian, gradients
 0 0\t# max name lengths
 0 0 0 0 0\t# common exprs
C0
o2
v0
v1
C1
n0
O0 0
o0
o5
o0
v0
n-1
n2
o44
v1
x1
0 1
r
2 1
4 3
b
0 0 5
2 0.1
0 0 4
k2
2
3
J0 2
0 0
1 0
J1 2
0 1
2 1
G0 1
2 2
"""


def test_read_and_solve():
    p = loads(MODEL)
    assert [v.kind for v in p.variables[:3]] == ["continuous", "continuous", "integer"]
    if not spatial.available():
        pytest.skip("needs the native kernels")
    r = solve(p)
    best = min((x - 1) ** 2 + math.exp(max(0.1, 1 / x)) + 2 * (3 - x) for x in (1, 2, 3))
    assert r.status == "optimal" and r.objective == pytest.approx(best)


@pytest.mark.skipif(not spatial.available(), reason="needs the native kernels")
def test_ampl_convention(tmp_path, capsys):
    stub = tmp_path / "small"
    stub.with_suffix(".nl").write_text(MODEL)
    assert main([str(stub), "-AMPL", "time_limit=20"]) == 0
    assert "optimal" in capsys.readouterr().out
    lines = stub.with_suffix(".sol").read_text().splitlines()
    assert lines[2] == "Options" and lines[-1] == "objno 0 0"
    assert [float(x) for x in lines[11:14]] == pytest.approx([2, 0.5, 1])
    assert main([str(stub), "-AMPL", "speed=9"]) != 0


@pytest.mark.parametrize(
    "old, new, message",
    [
        ("g3", "h3", "not an nl file"),
        ("o44", "o49", "Operator 49"),
        ("G0 1\n2 2\n", "L0\n", "segment"),
        ("x1\n0 1\n", "", None),
        ("J1 2\n0 1\n2 1\nG0 1\n2 2\n", "J1 2\n0 1\n", "too early"),
    ],
)
def test_files_that_differ(old, new, message):
    text = MODEL.replace(old, new)
    if message is None:
        assert loads(text).name == "model"
        return
    with pytest.raises(ValueError, match=message):
        loads(text)
