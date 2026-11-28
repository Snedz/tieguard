"""Unit tests for closed_loop package (no Docker / network)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from closed_loop.bayesian import beta_binomial_win_probability
from closed_loop.flagsmith_results import FlagsmithResultsClient, parse_variation_results
from closed_loop.loop import ClosedLoopEngine


class BayesianTest(unittest.TestCase):
    def test_variant_ahead_of_control(self) -> None:
        p = beta_binomial_win_probability(40, 1000, 55, 1000, rng=__import__("random").Random(0))
        self.assertGreater(p, 0.5)

    def test_near_tie(self) -> None:
        p = beta_binomial_win_probability(50, 1000, 50, 1000, rng=__import__("random").Random(1))
        self.assertGreater(p, 0.2)
        self.assertLess(p, 0.8)


class ParseResultsTest(unittest.TestCase):
    def test_parse_list(self) -> None:
        payload = [
            {"key": "control", "conversions": 10, "exposures": 500},
            {"multivariate_option_value": "variant_b", "total_conversions": 15, "samples": 500},
        ]
        stats = parse_variation_results(payload)
        self.assertEqual(len(stats), 2)
        self.assertEqual(stats[1].key, "variant_b")


class ClosedLoopEngineTest(unittest.TestCase):
    def test_propose_promote_when_clear_winner(self) -> None:
        def mock_get(url: str, headers: dict) -> tuple[int, object]:
            return 200, [
                {"key": "control", "conversions": 20, "exposures": 2000},
                {"key": "variant_b", "conversions": 80, "exposures": 2000},
            ]

        client = FlagsmithResultsClient(http_get=mock_get)
        engine = ClosedLoopEngine(client, win_threshold=0.85, min_exposures_per_arm=100)
        stats = engine.load_stats("env-key")
        proposal = engine.propose_next_variant(stats)
        self.assertEqual(proposal.winning_key, "variant_b")
        self.assertGreaterEqual(proposal.win_probability, 0.85)
        self.assertEqual(proposal.recommended_action, "promote_winner_as_default")

    def test_apply_requires_token(self) -> None:
        engine = ClosedLoopEngine(FlagsmithResultsClient(http_get=lambda u, h: (200, [])))
        stats = parse_variation_results(
            [
                {"key": "control", "conversions": 5, "exposures": 200},
                {"key": "b", "conversions": 6, "exposures": 200},
            ]
        )
        proposal = engine.propose_next_variant(stats)
        dry = engine.apply_flag_change(proposal, feature_key="checkout_cta")
        self.assertTrue(dry.dry_run)
        self.assertEqual(dry.payload["feature_key"], "checkout_cta")

    def test_apply_with_token_calls_execute(self) -> None:
        engine = ClosedLoopEngine(FlagsmithResultsClient(http_get=lambda u, h: (200, [])))
        stats = parse_variation_results(
            [
                {"key": "control", "conversions": 5, "exposures": 200},
                {"key": "b", "conversions": 6, "exposures": 200},
            ]
        )
        proposal = engine.propose_next_variant(stats)
        seen: list[dict] = []

        def execute(payload: dict) -> dict:
            seen.append(payload)
            return {"ok": True, "payload": payload}

        result = engine.apply_flag_change(
            proposal,
            feature_key="cta",
            approve_token="human-yes",
            execute_fn=execute,
        )
        self.assertTrue(seen)
        self.assertEqual(result["ok"], True)

class OfficialResultsShapeTest(unittest.TestCase):
    def test_parse_official_wrapper(self) -> None:
        payload = {
            "feature": "Checkout CTA",
            "variants": [
                {"variant": "control", "evaluations": 200, "conversions": 20, "conversion_rate": 0.1},
                {"variant": "variant_b", "evaluations": 200, "conversions": 30, "conversion_rate": 0.15},
            ],
            "statistics": {"winner": "variant_b"},
        }
        stats = parse_variation_results(payload)
        self.assertEqual(stats[0].key, "control")
        self.assertEqual(stats[0].exposures, 200)
        self.assertEqual(stats[1].conversions, 30)

    def test_parse_experimentation_results_document(self) -> None:
        payload = {
            "results": {
                "payload": {
                    "srm_p_value": 0.8,
                    "metrics": [
                        {
                            "metric_id": 3,
                            "variants": {
                                "control": {"n": 600, "sum": 72, "sum_squares": 72},
                                "variant_b": {"n": 600, "sum": 110, "sum_squares": 110},
                            },
                        }
                    ],
                }
            }
        }
        stats = parse_variation_results(payload)
        by_key = {s.key: s for s in stats}
        self.assertEqual(by_key["control"].exposures, 600)
        self.assertEqual(by_key["control"].conversions, 72)
        self.assertEqual(by_key["variant_b"].conversions, 110)


if __name__ == "__main__":
    unittest.main()
