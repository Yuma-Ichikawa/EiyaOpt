"""Parity screening must preserve the exact feasible set of each original MILP."""

import itertools
import random
import unittest
from time import perf_counter
from unittest.mock import patch

from eiyaopt.engines.structures import parity
from eiyaopt.schema import Problem
from eiyaopt.verify import verify


def binary(k):
    return {"name": k, "kind": "binary"}


def slack(k, lb=None, ub=None):
    return {"name": k, "kind": "integer", "lb": lb, "ub": ub}


def problem(variables, rows, objective=None, sense="min", offset=0):
    return Problem.model_validate(
        {
            "variables": variables,
            "sense": sense,
            "objective": objective or {},
            "offset": offset,
            "constraints": [
                {"name": f"r{i}", "terms": terms, "op": "==", "rhs": rhs}
                for i, (terms, rhs) in enumerate(rows)
            ],
        }
    )


class ParityTests(unittest.TestCase):
    def optimize(self, p):
        data = parity.recognize(p)
        self.assertIsNotNone(data)
        result = parity.run(p, data, perf_counter() + 5)
        if result.status == "optimal":
            self.assertEqual(result.bound, result.objective)
            self.assertEqual(result.gap, 0)
            self.assertTrue(verify(p, result.values, tolerance=0).valid)
        return result

    def test_unique_grid_solution(self):
        # Toggle a cell and its four neighbors. Build an independent 10x10
        # game with a known solution that turns every fourth switch on.
        n = 10
        cells = [(i, j) for i in range(n) for j in range(n)]
        variables = [binary(f"x{i}_{j}") for i, j in cells]
        objective = {v["name"]: 1 for v in variables}
        rows = []
        for i, j in cells:
            active = [(a, b) for a, b in cells if abs(i - a) + abs(j - b) <= 1]
            rhs = sum((n * a + b) % 4 == 0 for a, b in active) % 2
            terms = {f"x{a}_{b}": 1 for a, b in active}
            key = f"y{i}_{j}"
            variables.append(slack(key, 0))
            terms[key] = -2
            rows.append((terms, rhs))
        result = self.optimize(problem(variables, rows, objective))
        self.assertEqual(result.status, "optimal")
        self.assertEqual(result.objective, 25)
        self.assertEqual(result.details["rank"], n * n)
        self.assertEqual(result.details["checked"], 1)

    def test_equality_is_stronger_than_its_parity(self):
        p = problem([binary("x")], [({"x": 1}, 3)])
        self.assertEqual(self.optimize(p).status, "infeasible")
        p = problem([binary("x")], [({"x": 2}, 2)], {"x": 9})
        self.assertEqual(self.optimize(p).objective, 9)

    def test_fixed_binary_and_fractional_slack_bound(self):
        p = problem([dict(binary("x"), lb=1), slack("s", -0.25)], [({"x": 1, "s": 2}, -1)])
        self.assertEqual(self.optimize(p).status, "infeasible")
        p = problem([dict(binary("x"), ub=0), slack("s", 0.25, 0.75)], [({"x": 1, "s": -2}, 0)])
        self.assertEqual(self.optimize(p).status, "infeasible")

    def test_inconsistent_relaxation(self):
        p = problem(
            [binary("x"), binary("y"), slack("u"), slack("v")],
            [({"x": 1, "y": -1, "u": 2}, 0), ({"x": 3, "y": 1, "v": -2}, 1)],
        )
        result = self.optimize(p)
        self.assertEqual(result.status, "infeasible")
        self.assertEqual(result.details["checked"], 0)

    def test_free_slack_and_objective_above_binary64_precision(self):
        p = problem(
            [binary("x"), slack("y")],
            [({"x": 2, "y": 2}, -(10**12))],
            {"y": -(10**12), "x": 1},
            "max",
            -7,
        )
        result = self.optimize(p)
        self.assertEqual(result.values, {"x": 1, "y": -(10**12 // 2 + 1)})
        self.assertEqual(result.objective, 10**24 // 2 + 10**12 - 6)

    def test_unsupported_models(self):
        x, s = binary("x"), slack("s")
        for p in (
            problem([x, s], [({"x": 1}, 1)]),
            problem([x, s], [({"x": 1, "s": 3}, 1)]),
            problem([x, s], [({"x": 1, "s": 2}, 1), ({"s": -2}, 0)]),
            problem([x, s, slack("t")], [({"s": 2, "t": 2}, 0)]),
            problem([x], [({"x": 0.5}, 0)]),
            problem([x], [({"x": 1}, 0.5)]),
            problem([x], [({"x": 1}, 0)], {"x": 1.25}),
            problem([x, {"name": "v"}], [({"v": 1}, 1)]),
            problem([binary(f"x{i}") for i in range(20)], [({"x0": 1}, 1)]),
        ):
            self.assertIsNone(parity.recognize(p))
        spec = problem([x], [({"x": 1}, 0)]).model_dump()
        spec["constraints"][0]["op"] = ">="
        self.assertIsNone(parity.recognize(Problem.model_validate(spec)))

    def test_interruption(self):
        p = problem([binary("x"), slack("s")], [({"x": 2, "s": -2}, 0)], {"x": 8}, "max")
        data = parity.recognize(p)
        self.assertEqual(parity.run(p, data, -1.0).status, "limit")
        with patch.object(parity, "perf_counter", side_effect=(0.0, 0.1, 2.0)):
            result = parity.run(p, data, 1.0)
        self.assertEqual(result.status, "feasible")
        self.assertIsNone(result.bound)
        self.assertIsNone(result.gap)
        self.assertTrue(verify(p, result.values, tolerance=0).valid)

    def test_against_exhaustive_enumeration(self):
        rng = random.Random(91)
        for case in range(100):
            n, m = rng.randint(1, 4), rng.randint(1, 2)
            xs = [binary(f"x{i}") for i in range(n)]
            ys = [slack(f"y{i}", -2, 2) for i in range(m)]
            rows = []
            for v in ys:
                terms = {x["name"]: rng.randint(-3, 3) for x in xs}
                terms[v["name"]] = rng.choice([-2, 2])
                rows.append((terms, rng.randint(-3, 3)))
            costs = {v["name"]: rng.randint(-5, 5) for v in xs + ys}
            sense = rng.choice(["min", "max"])
            p = problem(xs + ys, rows, costs, sense, 3)
            scores = []
            for point in itertools.product(*([range(2)] * n + [range(-2, 3)] * m)):
                values = dict(zip(costs, point, strict=True))
                if all(sum(c * values[k] for k, c in a.items()) == b for a, b in rows):
                    scores.append(3 + sum(c * values[k] for k, c in costs.items()))
            with self.subTest(case=case):
                result = self.optimize(p)
                if scores:
                    self.assertEqual(result.status, "optimal")
                    self.assertEqual(result.objective, (min if sense == "min" else max)(scores))
                else:
                    self.assertEqual(result.status, "infeasible")
