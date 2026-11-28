"""Integration-style test: mock Flagsmith results → proposal → gated apply."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from closed_loop.loop import ClosedLoopEngine
from closed_loop.flagsmith_results import FlagsmithResultsClient


MOCK_RESULTS = [
    {"key": "control", "conversions": 30, "exposures": 3000},
    {"key": "variant_b", "conversions": 45, "exposures": 3000},
]


class MockComposeFlagsmith:
    """Stand-in when Docker Compose is not available on the agent host."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def http_get(self, url: str, headers: dict) -> tuple[int, object]:
        self.calls.append(url)
        if url.endswith("/api/v1/health/"):
            return 200, {"ok": True}
        if "experiments/results" in url:
            return 200, MOCK_RESULTS
        return 404, {"error": "not found"}

    def replay_closed_loop(self, environment_api_key: str) -> dict:
        client = FlagsmithResultsClient(
            base_url="http://127.0.0.1:8000",
            http_get=self.http_get,
        )
        health_status, _ = self.http_get("http://127.0.0.1:8000/api/v1/health/", {})
        engine = ClosedLoopEngine(client, win_threshold=0.85, min_exposures_per_arm=500)
        stats = client.get_experiment_results(environment_api_key)
        proposal = engine.propose_next_variant(stats, control_key="control")
        dry = engine.apply_flag_change(proposal, feature_key="demo_cta")
        return {
            "health_ok": health_status == 200,
            "proposal": proposal.to_json_dict(),
            "dry_run": dry.dry_run,
            "dry_payload": dry.payload,
        }


class ClosedLoopIntegrationTest(unittest.TestCase):
    def test_mock_compose_pipeline(self) -> None:
        mock = MockComposeFlagsmith()
        out = mock.replay_closed_loop("env-test-key")
        self.assertTrue(out["health_ok"])
        self.assertEqual(out["proposal"]["winning_key"], "variant_b")
        self.assertGreater(out["proposal"]["win_probability"], 0.7)
        self.assertTrue(out["dry_run"])
        self.assertIn("set_default_variation", out["dry_payload"])
        self.assertTrue(any("health" in u for u in mock.calls))

    def test_snapshot_fixture(self) -> None:
        fixture = ROOT / "tests" / "fixtures" / "mock_experiment_results.json"
        payload = json.loads(fixture.read_text(encoding="utf-8"))
        client = FlagsmithResultsClient(http_get=lambda u, h: (200, payload))
        engine = ClosedLoopEngine(client)
        stats = client.get_experiment_results("fixture-env")
        proposal = engine.propose_next_variant(stats)
        self.assertIn(proposal.recommended_action, (
            "continue_experiment",
            "promote_winner_as_default",
        ))


if __name__ == "__main__":
    unittest.main()