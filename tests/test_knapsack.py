"""Differential, arithmetic, resource and reconstruction checks for both kernels."""

import itertools
import random
import unittest
from unittest.mock import patch

from eiyaopt.engines.structures import knapsack


def exhaustive(weights, profits, capacity):
    return max(
        sum(value for value, picked in zip(profits, bits) if picked)
        for bits in itertools.product([0, 1], repeat=len(weights))
        if sum(w for w, picked in zip(weights, bits) if picked) <= capacity
    )


class KnapsackTests(unittest.TestCase):
    def verify_optimum(self, weights, profits, capacity, expected):
        for run in (knapsack.solve, knapsack._python_solve):
            bits, optimal, bound, method = run(weights, profits, capacity, 10)
            self.assertEqual(len(bits), len(weights))
            self.assertTrue(set(bits) <= {0, 1})
            self.assertLessEqual(sum(x * w for x, w in zip(bits, weights)), capacity)
            self.assertEqual(sum(x * p for x, p in zip(bits, profits)), expected)
            self.assertTrue(optimal)
            self.assertEqual(bound, expected)
            self.assertTrue(method)

    def test_exhaustive_differential(self):
        rng = random.Random(419)
        for case in range(240):
            n = rng.randint(1, 10)
            weights = [rng.randint(0, 50) for _ in range(n)]
            if case % 4 == 0:
                profits = [rng.randint(-20, 70) for _ in weights]
            else:
                d = (0, 7, -8, 0)[case % 4]
                profits = [w + d for w in weights]
            capacity = rng.randint(0, sum(weights))
            with self.subTest(case=case):
                self.verify_optimum(
                    weights, profits, capacity, exhaustive(weights, profits, capacity)
                )

    def test_larger_instances_against_independent_capacity_dp(self):
        rng = random.Random(446)
        for case in range(60):
            capacity = rng.randint(50, 225)
            weights = [rng.randint(1, 40) for _ in range(50)]
            profits = [rng.randint(1, 300) for _ in weights]
            row = [0] * (capacity + 1)
            for w, p in zip(weights, profits):
                for k in range(capacity, w - 1, -1):
                    row[k] = max(row[k], row[k - w] + p)
            with self.subTest(case=case):
                self.verify_optimum(weights, profits, capacity, row[-1])

    def test_reductions(self):
        self.verify_optimum([], [], 0, 0)
        self.verify_optimum([0, 0, 1], [3, -5, 19], 0, 3)
        self.verify_optimum([1, 1, 1], [0, -2, 4], 100, 4)
        self.verify_optimum([6, 5, 4], [10, 8, 6], 9, 14)
        self.verify_optimum([8, 10, 24], [12, 15, 33], 17, 15)

    def test_cardinality_and_three_exchanges(self):
        weights = [100] * 3 + [107] * 3
        for d, capacity in [(2, 321), (-1, 300), (0, 321)]:
            profits = [w + d for w in weights]
            self.verify_optimum(weights, profits, capacity, capacity + 3 * d)

    def test_cross_products_exceed_signed_64_bits(self):
        huge = 10**12
        weights = [huge // 2, huge // 2 - 1, huge - 1, 0, 1]
        profits = [huge - 1, huge - 3, huge, huge, 9]
        self.verify_optimum(weights, profits, huge, 3 * huge + 5)

    def test_timeout_still_has_feasible_incumbent_and_safe_bound(self):
        for run in (knapsack.solve, knapsack._python_solve):
            weights, profits = [6, 5, 4], [10, 8, 6]
            bits, optimal, bound, _ = run(weights, profits, 9, 1e-250)
            self.assertLessEqual(sum(x * w for x, w in zip(bits, weights)), 9)
            self.assertGreaterEqual(bound, 14)
            if optimal:  # a coarse clock may not notice that any time has passed
                self.assertEqual(sum(x * p for x, p in zip(bits, profits)), 14)

    def test_validation(self):
        for weights, profits, capacity, limit in [
            ([1], [], 0, 1),
            ([-1], [2], 3, 1),
            ([1.0], [1], 2, 1),
            ([1], [True], 1, 1),
            ([1], [2**200], 1, 1),
            ([10**12 + 1], [1], 1, 1),
            ([1], [1], -1, 1),
            ([0], [0], 0, float("nan")),
            ([1], [1], 0, 0),
        ]:
            with (
                self.subTest(weights=weights, profits=profits, capacity=capacity, limit=limit),
                self.assertRaises(ValueError),
            ):
                knapsack.solve(weights, profits, capacity, limit)
        with self.assertRaises(knapsack.Unsupported):
            knapsack.solve([1] * 200_001, [1] * 200_001, 20, 1)

    def test_source_install_without_native_extension(self):
        with patch.object(knapsack, "_knapsack", None):
            result = knapsack.solve([6, 5, 4], [10, 8, 6], 9, 1)
            self.assertEqual(result, ([0, 1, 1], True, 14, "python-sparse-dp"))
            with self.assertRaises(knapsack.Unsupported):
                knapsack.solve([2**i for i in range(20)], [1] * 20, 2**19, 10)

    @unittest.skipUnless(knapsack.HAS_NATIVE, "optional C++17 kernel unavailable")
    def test_native_certificate_above_double_precision(self):
        n = 10_000
        chosen, optimal, bound, _ = knapsack.solve([1] * n, [10**12] * n, n - 1, 1)
        self.assertEqual(sum(chosen), n - 1)
        self.assertTrue(optimal)
        self.assertEqual(bound, (n - 1) * 10**12)


if __name__ == "__main__":
    unittest.main()
