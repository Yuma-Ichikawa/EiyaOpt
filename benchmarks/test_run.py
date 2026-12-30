"""Comparison logic is testable without any commercial solver."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from . import run


@pytest.mark.parametrize("family", run.FAMILIES)
def test_deterministic_generation(family):
    first = run.example(family, 4)
    assert first == run.example(family, 4)
    assert first.objective != run.example(family, 5).objective
    if family == "assignment":
        assert len(first.variables) == 28**2
        assert all(row.op == "==" for row in first.constraints)
    if family == "interval":
        for var in first.variables:
            indices = [i for i, r in enumerate(first.constraints) if var.name in r.terms]
            assert indices == list(range(min(indices), max(indices) + 1))


def test_same_lp_relaxation():
    mip, lp = (run.example(group, 1) for group in ("milp", "lp"))
    assert lp.constraints == mip.constraints
    assert lp.objective == mip.objective
    assert {v.kind for v in mip.variables} == {"integer", "binary", "continuous"}
    assert {v.kind for v in lp.variables} == {"continuous"}


def test_timeout_and_failure_records_remain_visible(monkeypatch):
    problem = run.example("subset_sum", 3)

    def fail(*args, **kwargs):
        raise RuntimeError("test failure")

    monkeypatch.setattr(run, "solve", fail)
    record = run.run_once(problem, "auto", 0, 1, None)
    assert record["status"] == "error"
    assert "test failure" in record["message"]
    assert record["wall_s"] >= 0
    cases = [
        {"group": "demo", "median_s": {"auto": 2, "highs": 3}, "runs": []},
        {
            "group": "demo",
            "median_s": {"auto": 10},
            "runs": [{"requested": "highs", "status": "limit"}],
        },
        {"group": "demo", "median_s": {}, "runs": [record]},
    ]
    summary = run.summarize(cases, ["auto", "highs"])["ALL"]
    assert summary["highs"]["cases"] == 3
    assert summary["highs"]["optimal"] == 1
    assert summary["highs"]["paired"] == 1
    assert summary["highs"]["median_ratio_to_auto"] == 1.5
    assert summary["highs"]["statuses"]["limit"] == 1
    assert summary["auto"]["statuses"]["error"] == 1


@pytest.mark.parametrize(
    ("candidate", "reported", "expected"),
    [(1.0, 6, "optimal"), (0.5, 4, "invalid"), (1.0, 5, "invalid")],
)
def test_independent_validation(monkeypatch, candidate, reported, expected):
    problem = tiny()
    fake = answer("auto", candidate, reported)
    monkeypatch.setattr(run, "solve", lambda *a, **kw: fake)
    result = run.run_once(problem, "auto", 0, 1, None)
    assert result["status"] == expected
    assert result["verified"] == (expected == "optimal")


def test_conflicts_include_better_feasible_points():
    optimal = {"status": "optimal", "objective": 2, "verified": True}
    incumbent = {"status": "feasible", "objective": 3, "verified": True}
    assert run.conflicts([optimal, incumbent], "max")
    assert run.conflicts([optimal, incumbent], "min") is None
    assert run.conflicts([optimal, {**incumbent, "status": "optimal"}], "min")
    assert run.conflicts([optimal, {"status": "infeasible", "verified": None}], "min")


def tiny():
    return run.Problem.model_validate(
        {
            "sense": "max",
            "variables": [{"name": "x", "kind": "binary"}],
            "objective": {"x": 4},
            "offset": 2,
        }
    )


def answer(engine, candidate=1, objective=6):
    return SimpleNamespace(
        engine=engine,
        values={"x": candidate},
        objective=objective,
        elapsed=0,
        gap=0.0,
        bound=objective,
        status="optimal",
        message="",
    )


def test_local_glob_rotation_and_hashes(tmp_path, monkeypatch):
    model = tmp_path / "example.json"
    model.write_text(tiny().model_dump_json(), encoding="utf-8")
    report = tmp_path / "report.json"

    def stub(p, **kw):
        assert kw["relative_gap"] == 0
        return answer(kw["engine"])

    monkeypatch.setattr(run, "solve", stub)
    args = ["--glob", str(model), "--repeats", "2", "--out", str(report)]
    assert run.main(args) == 0
    doc = json.loads(report.read_text(encoding="utf-8"))
    (case,) = doc["cases"]
    assert case["file_sha256"] == hashlib.sha256(model.read_bytes()).hexdigest()
    assert len(case["sha256"]) == 64
    assert [r["requested"] for r in case["runs"]] == ["auto", "highs", "highs", "auto"]
    assert [r["seed"] for r in case["runs"]] == [20261231, 20261231, 20261232, 20261232]
    assert all(r["verified"] for r in case["runs"])
    assert doc["summary"]["ALL"]["auto"]["optimal"] == 1
    model.write_text("bad json", encoding="utf-8")
    assert run.main(args) == 1
    doc = json.loads(report.read_text(encoding="utf-8"))
    assert doc["cases"][0]["error"]
    assert doc["summary"]["ALL"]["auto"]["optimal"] == 0


def test_input_cannot_be_overwritten(tmp_path):
    source = tmp_path / "source.json"
    source.write_text("preserve me", encoding="utf-8")
    with pytest.raises(SystemExit):
        run.main(["--glob", str(source), "--out", str(source)])
    assert source.read_text(encoding="utf-8") == "preserve me"
