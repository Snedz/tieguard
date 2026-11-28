"""Calibration: how often does TieGuard's own arithmetic call a TRUE tie a winner, and when does SRM veto?"""
import random
import unittest

from closed_loop.bayesian import beta_binomial_win_probability
from closed_loop.flagsmith_results import VariationStats
from closed_loop.guard_checks import diagnose, srm_cutoff


class CalibrationTest(unittest.TestCase):
    def test_true_ties_rarely_cross_the_095_line(self) -> None:
        rng = random.Random(2026)
        trials, crossed = 300, 0
        for _ in range(trials):
            n = 700
            c = sum(rng.random() < 0.12 for _ in range(n))
            v = sum(rng.random() < 0.12 for _ in range(n))
            p = beta_binomial_win_probability(c, n, v, n, samples=3000, rng=random.Random(rng.random()))
            crossed += p >= 0.95
        rate = crossed / trials
        # Expected ~5% by construction (a uniform-prior posterior is ~uniform under the null).
        self.assertLessEqual(rate, 0.11, f"false-promote rate on A/A was {rate:.3f}")

    def test_srm_uses_the_strict_threshold(self) -> None:
        def srm(a: int, b: int) -> bool:
            stats = [VariationStats("control", 10, a), VariationStats("variant_b", 10, b)]
            return any(f.code == "sample_ratio_mismatch" for f in diagnose(stats, expected_weights={"control": 50, "variant_b": 50}))

        self.assertFalse(srm(811, 689))  # p ~ 0.002: noisy but not a veto
        self.assertFalse(srm(520, 480))
        self.assertTrue(srm(1629, 794))
        self.assertTrue(srm(802, 202))
        self.assertAlmostEqual(srm_cutoff(2), 10.828, places=3)


if __name__ == "__main__":
    unittest.main()
