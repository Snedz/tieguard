"""Management API client — dry-run gates, no network."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from closed_loop.human_gate import DryRunResult
from closed_loop.management_client import FlagsmithManagementClient, HypothesisInput


class ManagementClientTest(unittest.TestCase):
    def _hypothesis(self) -> HypothesisInput:
        return HypothesisInput(
            project_id=7,
            environment_api_key="ser.api-key",
            feature_name="Demo",
            feature_key="demo_cta",
            hypothesis="Test hypothesis",
            variations=[
                {"key": "control", "value": "A", "weightPercent": 50},
                {"key": "variant_b", "value": "B", "weightPercent": 50},
            ],
            metric={"name": "conv", "event_key": "conv", "expected_direction": "increase"},
        )

    def test_plan_has_sdk_checklist(self) -> None:
        client = FlagsmithManagementClient()
        plan = client.plan_experiment(self._hypothesis())
        self.assertIn("experiment_rollout", plan.experiment_payload)
        self.assertGreaterEqual(len(plan.sdk_checklist), 2)

    def test_create_feature_dry_run_without_token(self) -> None:
        client = FlagsmithManagementClient()
        result = client.create_feature(self._hypothesis())
        self.assertIsInstance(result, DryRunResult)
        self.assertEqual(result.action, "create_feature")
        self.assertIn("initial_value", result.payload)
        self.assertNotIn("key", result.payload)

    def test_create_feature_executes_with_token(self) -> None:
        seen: list[tuple[str, str, dict, dict | None]] = []

        def http(method, url, headers, body):
            seen.append((method, url, headers, body))
            if "mv-options" in url:
                return 201, {"id": 5, "key": "variant_b", "default_percentage_allocation": 50}
            return 201, {"id": 99, "name": "Demo"}

        client = FlagsmithManagementClient(http_request=http)
        result = client.create_feature(self._hypothesis(), approve_token="human-yes")
        self.assertEqual(result["id"], 99)
        self.assertEqual(result["control_key"], "control")
        self.assertEqual(len(result["multivariate_options"]), 1)
        self.assertEqual(result["multivariate_options"][0]["key"], "variant_b")
        self.assertTrue(seen)
        self.assertEqual(seen[0][0], "POST")
        self.assertNotIn("key", seen[0][3] or {})
        option_posts = [s for s in seen if s[0] == "POST" and "mv-options" in s[1]]
        self.assertEqual(len(option_posts), 1)
        self.assertEqual(option_posts[0][3]["key"], "variant_b")
        self.assertNotEqual(option_posts[0][3]["key"], "control")

    def test_create_metric_uses_experiment_metrics_path_and_v1_definition(self) -> None:
        seen: list[tuple[str, str, dict | None]] = []

        def http(method, url, headers, body):
            seen.append((method, url, body))
            return 201, {"id": 3, "name": "conv"}

        client = FlagsmithManagementClient(http_request=http)
        result = client.create_metric(self._hypothesis(), approve_token="human-yes")
        self.assertEqual(result["id"], 3)
        self.assertIn("/experiment-metrics/", seen[0][1])
        self.assertNotIn("/metrics/", seen[0][1].rsplit("experiment-metrics", 1)[-1])
        self.assertEqual(seen[0][2]["definition"], {"version": 1, "event": "conv"})
        self.assertEqual(seen[0][2]["aggregation"], "occurrence")
        self.assertEqual(seen[0][2]["direction"], "up")

    def test_create_experiment_requires_rollout_value_and_option_ids(self) -> None:
        seen: list[dict | None] = []

        def http(method, url, headers, body):
            seen.append(body)
            return 201, {"id": 8, "name": "Demo experiment"}

        client = FlagsmithManagementClient(http_request=http)
        result = client.create_experiment(
            self._hypothesis(),
            feature_id=99,
            metric_id=3,
            approve_token="human-yes",
            multivariate_options=[{"id": 5, "key": "variant_b", "default_percentage_allocation": 50}],
            control_value="A",
        )
        self.assertEqual(result["id"], 8)
        rollout = seen[0]["experiment_rollout"]
        self.assertEqual(rollout["feature_state_value"], {"type": "string", "value": "A"})
        self.assertEqual(
            rollout["multivariate_feature_state_values"],
            [{"multivariate_feature_option": 5, "percentage_allocation": 50.0}],
        )

    def test_ensure_warehouse_posts_postgres_event_store(self) -> None:
        seen: list[tuple[str, str, dict | None]] = []

        def http(method, url, headers, body):
            seen.append((method, url, body))
            if method == "GET":
                return 200, []
            return 201, {"id": 1, "warehouse_type": "postgres", "config": {"source": "flagsmith_database"}}

        client = FlagsmithManagementClient(http_request=http)
        result = client.ensure_warehouse(self._hypothesis(), approve_token="human-yes")
        self.assertTrue(result["event_store"])
        post = [s for s in seen if s[0] == "POST"][0]
        self.assertEqual(post[2]["warehouse_type"], "postgres")
        self.assertEqual(post[2]["config"], {"source": "flagsmith_database"})

    def test_ensure_warehouse_repairs_unusable_connection(self) -> None:
        seen: list[str] = []

        def http(method, url, headers, body):
            seen.append(method)
            if method == "GET":
                return 200, [{"id": 9, "warehouse_type": "flagsmith", "config": None}]
            if method == "PATCH":
                return 400, {"config": "Flagsmith warehouse does not accept configuration."}
            if method == "DELETE":
                return 204, {}
            return 201, {"id": 10, "warehouse_type": "postgres", "config": {"source": "flagsmith_database"}}

        client = FlagsmithManagementClient(http_request=http)
        result = client.ensure_warehouse(self._hypothesis(), approve_token="human-yes")
        self.assertIn("POST", seen)
        self.assertIn("DELETE", seen)
        self.assertTrue(result["event_store"])

    def test_start_experiment_posts_start_path(self) -> None:
        seen: list[tuple[str, str]] = []

        def http(method, url, headers, body):
            seen.append((method, url))
            return 200, {"id": 8, "status": "running"}

        client = FlagsmithManagementClient(http_request=http)
        result = client.start_experiment("ser.api-key", 8, approve_token="human-yes")
        self.assertEqual(result["status"], "running")
        self.assertEqual(seen[0][0], "POST")
        self.assertIn("/experiments/8/start/", seen[0][1])

    def test_start_experiment_treats_already_running_as_ok(self) -> None:
        def http(method, url, headers, body):
            return 400, {"detail": "Unable to transition experiment status."}

        client = FlagsmithManagementClient(http_request=http)
        result = client.start_experiment("ser.api-key", 8, approve_token="human-yes")
        self.assertTrue(result["already_started"])


    def test_promote_patches_environment_feature_state(self) -> None:
        seen: list[tuple[str, str, dict | None]] = []

        def http(method, url, headers, body):
            seen.append((method, url, body))
            if method == "GET" and url.endswith("/projects/7/features/"):
                return 200, {"results": [{"id": 3, "name": "Demo"}]}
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
                                {
                                    "id": 5,
                                    "multivariate_feature_option": 3,
                                    "percentage_allocation": 0.0,
                                }
                            ],
                        }
                    ]
                }
            if method == "PATCH" and "/featurestates/5/" in url:
                return 200, {
                    "id": 5,
                    "feature_state_value": body["feature_state_value"],
                    "multivariate_feature_state_values": body["multivariate_feature_state_values"],
                }
            return 500, {"detail": url}

        client = FlagsmithManagementClient(http_request=http)
        result = client.apply_proposal(
            environment_api_key="ser.api-key",
            project_id=7,
            feature_name="Demo",
            variant_key="variant_b",
            action="promote_winner_as_default",
            approve_token="human-yes",
        )
        self.assertTrue(result["applied"])
        self.assertEqual(result["before_value"], "Complete purchase")
        self.assertEqual(result["after_value"], "Buy now")
        patches = [s for s in seen if s[0] == "PATCH"]
        self.assertEqual(len(patches), 1)
        self.assertIn("/environments/ser.api-key/featurestates/5/", patches[0][1])
        body = patches[0][2]
        self.assertEqual(body["feature_state_value"], "Buy now")
        self.assertEqual(body["multivariate_feature_state_values"][0]["percentage_allocation"], 100.0)
        self.assertEqual(body["multivariate_feature_state_values"][0]["multivariate_feature_option"], 3)

    def test_continue_experiment_does_not_write(self) -> None:
        seen: list = []

        def http(method, url, headers, body):
            seen.append((method, url))
            return 500, {"detail": "should not be called"}

        client = FlagsmithManagementClient(http_request=http)
        result = client.execute_proposal(
            environment_api_key="ser.api-key",
            project_id=7,
            feature_name="Demo",
            variant_key="variant_b",
            action="continue_experiment",
        )
        self.assertFalse(result["applied"])
        self.assertEqual(result["action"], "continue_experiment")
        self.assertEqual(seen, [])

    def test_apply_proposal_dry_run_without_token(self) -> None:
        client = FlagsmithManagementClient()
        result = client.apply_proposal(
            environment_api_key="ser.api-key",
            project_id=7,
            feature_name="Demo",
            variant_key="variant_b",
            action="promote_winner_as_default",
        )
        self.assertIsInstance(result, DryRunResult)
        self.assertEqual(result.action, "apply_proposal")
        self.assertEqual(result.payload["action"], "promote_winner_as_default")



    def test_create_experiment_reuses_existing_active(self) -> None:
        seen: list[tuple[str, str]] = []

        def http(method, url, headers, body):
            seen.append((method, url))
            if method == "POST" and url.rstrip("/").endswith("/experiments"):
                return 409, {"detail": "An active experiment already exists for this feature."}
            if method == "GET" and url.rstrip("/").endswith("/experiments"):
                return 200, {
                    "results": [
                        {"id": 3, "feature": 3, "name": "Demo experiment", "status": "running"}
                    ]
                }
            return 500, {"detail": url}

        client = FlagsmithManagementClient(http_request=http)
        result = client.create_experiment(
            self._hypothesis(),
            feature_id=3,
            metric_id=3,
            approve_token="human-yes",
            multivariate_options=[{"id": 3, "key": "variant_b", "default_percentage_allocation": 50}],
            control_value="A",
        )
        self.assertTrue(result["existing"])
        self.assertEqual(result["id"], 3)
        self.assertTrue(any(m == "POST" for m, _ in seen))
        self.assertTrue(any(m == "GET" for m, _ in seen))


if __name__ == "__main__":
    unittest.main()
