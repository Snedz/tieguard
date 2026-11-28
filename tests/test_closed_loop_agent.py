"""Full agent pipeline — mock results, gated writes."""
from __future__ import annotations

import json
import time
import subprocess
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from closed_loop.agent import ClosedLoopExperimentAgent, default_hypothesis


MOCK = [
    {"key": "control", "conversions": 30, "exposures": 3000},
    {"key": "variant_b", "conversions": 45, "exposures": 3000},
]


class ClosedLoopAgentTest(unittest.TestCase):
    def setUp(self) -> None:
        for key in (
            "FLAGSMITH_CREATE_APPROVE_TOKEN",
            "FLAGSMITH_ROLLOUT_APPROVE_TOKEN",
            "FLAGSMITH_API_TOKEN",
        ):
            os.environ.pop(key, None)
        os.environ["FLAGSMITH_FORCE_MOCK"] = "1"

    def test_pipeline_dry_run(self) -> None:
        agent = ClosedLoopExperimentAgent()
        out = agent.run_pipeline(
            default_hypothesis(),
            mock_results=MOCK,
        )
        self.assertTrue(out["author"]["create_approve_token_required"])
        steps = [s["step"] for s in out["author"]["steps"]]
        self.assertIn("start_experiment", steps)
        start = next(s for s in out["author"]["steps"] if s["step"] == "start_experiment")
        self.assertTrue(start["dry_run"])
        self.assertTrue(out["close_loop"]["rollout_approve_token_required"])
        self.assertEqual(out["close_loop"]["proposal"]["winning_key"], "variant_b")
        self.assertIn("doctor", out["close_loop"])
        self.assertTrue(out["close_loop"]["preregister_gate"]["ok"])
        self.assertEqual(out["close_loop"]["proposal"]["recommended_action"], "promote_winner_as_default")

    def test_cli_json(self) -> None:
        script = ROOT / "scripts" / "closed_loop_agent.py"
        proc = subprocess.run(
            [sys.executable, str(script), "--mock-results"],
            capture_output=True,
            text=True,
            check=True,
            env={**dict(__import__("os").environ), "FLAGSMITH_FORCE_MOCK": "1"},
        )
        data = json.loads(proc.stdout)
        self.assertIn("author", data)
        self.assertIn("close_loop", data)


    def test_judge_quickstart_under_five_seconds(self) -> None:
        script = ROOT / "scripts" / "judge_quickstart.sh"
        self.assertTrue(script.is_file())
        env = {
            **os.environ,
            "FLAGSMITH_CREATE_APPROVE_TOKEN": "should-not-leak",
            "FLAGSMITH_ROLLOUT_APPROVE_TOKEN": "should-not-leak",
            "FLAGSMITH_API_TOKEN": "should-not-leak",
        }
        t0 = time.perf_counter()
        proc = subprocess.run(
            ["bash", str(script)],
            capture_output=True,
            text=True,
            check=False,
            env=env,
        )
        elapsed = time.perf_counter() - t0
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertLess(elapsed, 5.0, f"judge quickstart took {elapsed:.3f}s")
        data = json.loads(proc.stdout)
        self.assertIn("author", data)
        self.assertIn("close_loop", data)
        self.assertTrue(data["close_loop"]["rollout"]["dry_run"])
        self.assertTrue(data["close_loop"]["preregister_gate"]["ok"])
        self.assertNotIn("should-not-leak", proc.stdout)
        self.assertNotIn("should-not-leak", proc.stderr)


TIE = [
    {"key": "control", "conversions": 85, "exposures": 600},
    {"key": "variant_b", "conversions": 85, "exposures": 600},
]


def _promote_http():
    seen: list[tuple[str, str]] = []

    def http(method, url, headers, body):
        seen.append((method, url))
        if method == "GET" and url.rstrip("/").endswith("/features"):
            return 200, {"results": [{"id": 3, "name": "Checkout CTA"}]}
        if method == "GET" and "mv-options" in url:
            return 200, [{"id": 3, "key": "variant_b", "string_value": "Buy now"}]
        if method == "GET" and url.endswith("/featurestates/"):
            return 200, {
                "results": [
                    {
                        "id": 5,
                        "feature": 3,
                        "enabled": True,
                        "feature_state_value": "Complete purchase",
                        "multivariate_feature_state_values": [
                            {"id": 5, "multivariate_feature_option": 3, "percentage_allocation": 0.0}
                        ],
                    }
                ]
            }
        if method == "PATCH" and "/featurestates/5/" in url:
            return 200, {
                "id": 5,
                "feature_state_value": "Buy now",
                "multivariate_feature_state_values": body["multivariate_feature_state_values"],
            }
        return 500, {"detail": url}

    return http, seen


class ClosedLoopPromoteTest(unittest.TestCase):
    def setUp(self) -> None:
        for key in (
            "FLAGSMITH_CREATE_APPROVE_TOKEN",
            "FLAGSMITH_ROLLOUT_APPROVE_TOKEN",
            "FLAGSMITH_API_TOKEN",
        ):
            os.environ.pop(key, None)

    def test_close_loop_promote_writes_feature_state(self) -> None:
        http, seen = _promote_http()
        agent = ClosedLoopExperimentAgent(http_request=http, win_threshold=0.85, min_exposures=500)
        out = agent.close_loop(
            "ser.api-key",
            feature_key="checkout_cta",
            feature_name="Checkout CTA",
            project_id=7,
            rollout_approve_token="human-yes",
            mock_stats=MOCK,
            metric_event="checkout_click",
            metric_name="checkout_click",
            stable_identifier="synth-",
        )
        self.assertEqual(out["proposal"]["recommended_action"], "promote_winner_as_default")
        self.assertTrue(out["preregister_gate"]["ok"])
        self.assertFalse(out["rollout"]["dry_run"])
        self.assertTrue(out["rollout"]["result"]["applied"])
        self.assertEqual(out["rollout"]["result"]["after_value"], "Buy now")
        self.assertTrue(any(m == "PATCH" for m, _ in seen))

    def test_close_loop_promote_blocked_without_preregister(self) -> None:
        http, seen = _promote_http()
        agent = ClosedLoopExperimentAgent(http_request=http, win_threshold=0.85, min_exposures=500)
        out = agent.close_loop(
            "ser.api-key",
            feature_key="checkout_cta",
            feature_name="Checkout CTA",
            project_id=7,
            rollout_approve_token="human-yes",
            mock_stats=MOCK,
        )
        self.assertEqual(out["proposal"]["recommended_action"], "do_not_promote")
        self.assertFalse(out["preregister_gate"]["ok"])
        self.assertIn("pre_registered_metric", out["preregister_gate"]["missing"])
        self.assertIn("stable_identifier", out["preregister_gate"]["missing"])
        self.assertTrue(out["rollout"]["dry_run"])
        self.assertFalse(out["rollout"].get("applied"))
        self.assertEqual(seen, [], "missing pre-register fields must not PATCH Flagsmith")

    def test_close_loop_promote_blocked_without_stable_id(self) -> None:
        http, seen = _promote_http()
        agent = ClosedLoopExperimentAgent(http_request=http, win_threshold=0.85, min_exposures=500)
        out = agent.close_loop(
            "ser.api-key",
            feature_key="checkout_cta",
            feature_name="Checkout CTA",
            project_id=7,
            rollout_approve_token="human-yes",
            mock_stats=MOCK,
            metric_event="checkout_click",
            metric_name="checkout_click",
        )
        self.assertEqual(out["proposal"]["recommended_action"], "do_not_promote")
        self.assertEqual(out["preregister_gate"]["missing"], ["stable_identifier"])
        self.assertEqual(seen, [], "missing stable identifier must not PATCH Flagsmith")

    def test_close_loop_continue_with_token_does_not_write(self) -> None:
        http, seen = _promote_http()
        agent = ClosedLoopExperimentAgent(http_request=http, win_threshold=0.85, min_exposures=500)
        out = agent.close_loop(
            "ser.api-key",
            feature_key="checkout_cta",
            feature_name="Checkout CTA",
            project_id=7,
            rollout_approve_token="human-yes",
            mock_stats=TIE,
        )
        self.assertEqual(out["proposal"]["recommended_action"], "continue_experiment")
        self.assertFalse(out["rollout"]["dry_run"])
        self.assertFalse(out["rollout"]["result"]["applied"])
        self.assertEqual(seen, [], "continue_experiment must not call Flagsmith")


    def test_close_loop_srm_vetoes_promote_even_with_rollout_token(self) -> None:
        """A sample-ratio-mismatch ERROR must stop the live write, not only the MCP dry-run."""
        http, seen = _promote_http()
        agent = ClosedLoopExperimentAgent(http_request=http, win_threshold=0.85, min_exposures=500)
        skewed = [
            {"key": "control", "conversions": 200, "exposures": 2000},
            {"key": "variant_b", "conversions": 120, "exposures": 600},
        ]
        out = agent.close_loop(
            "ser.api-key",
            feature_key="checkout_cta",
            feature_name="Checkout CTA",
            project_id=7,
            rollout_approve_token="human-yes",
            mock_stats=skewed,
            metric_event="checkout_click",
            metric_name="checkout_click",
            stable_identifier="synth-",
            expected_weights={"control": 50.0, "variant_b": 50.0},
        )
        self.assertEqual(out["proposal"]["recommended_action"], "do_not_promote")
        self.assertIn("sample_ratio_mismatch", out["rollout"]["payload"]["guard_errors"])
        self.assertTrue(out["rollout"]["dry_run"])
        self.assertFalse(out["rollout"].get("applied"))
        self.assertEqual(seen, [], "a guard ERROR must not PATCH Flagsmith even with a rollout token")
        self.assertEqual(out["doctor"][0]["code"], "sample_ratio_mismatch")

    def test_close_loop_healthy_split_still_promotes_with_token(self) -> None:
        http, seen = _promote_http()
        agent = ClosedLoopExperimentAgent(http_request=http, win_threshold=0.85, min_exposures=500)
        out = agent.close_loop(
            "ser.api-key",
            feature_key="checkout_cta",
            feature_name="Checkout CTA",
            project_id=7,
            rollout_approve_token="human-yes",
            mock_stats=MOCK,
            metric_event="checkout_click",
            metric_name="checkout_click",
            stable_identifier="synth-",
        )
        self.assertEqual(out["proposal"]["recommended_action"], "promote_winner_as_default")
        self.assertTrue(any(m == "PATCH" for m, _ in seen))


if __name__ == "__main__":
    unittest.main()
