"""Copyable pre-registered-metric / stable-id template is safe and self-contained."""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATE = ROOT / "templates" / "pre_registered_experiment.py"


def _load():
    import sys

    spec = importlib.util.spec_from_file_location("pre_registered_experiment", TEMPLATE)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load template")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


class PreRegisteredTemplateTest(unittest.TestCase):
    def test_example_plan_is_ready_and_self_contained(self) -> None:
        self.assertTrue(TEMPLATE.is_file())
        text = TEMPLATE.read_text(encoding="utf-8")
        self.assertNotIn("echo $", text)
        self.assertNotIn("FLAGSMITH_CREATE_APPROVE_TOKEN", text)
        self.assertNotIn("FLAGSMITH_ROLLOUT_APPROVE_TOKEN", text)
        self.assertIn("pre-register", text.lower())
        self.assertIn("stable", text.lower())
        # Standalone: no repo-relative imports.
        self.assertNotIn("from closed_loop", text)
        self.assertNotIn("import closed_loop", text)

        mod = _load()
        self.assertEqual(mod.validate_plan(mod.EXAMPLE_PLAN), [])
        self.assertTrue(mod.plan_is_ready(mod.EXAMPLE_PLAN))
        self.assertEqual(mod.main(), 0)

    def test_rejects_empty_metric_and_unstable_id(self) -> None:
        mod = _load()
        broken = mod.ExperimentPlan(
            flag_name="checkout_cta",
            hypothesis="Buy now increases checkout_completed events.",
            metric_event="",
            variants=("a", "b"),
            identifier_prefix="uuid-per-request",
            min_exposures_per_arm=500,
        )
        errors = " ".join(mod.validate_plan(broken))
        self.assertIn("metric_event", errors)
        self.assertIn("uuid-per-request", errors)

    def test_rejects_metric_goal_mismatch(self) -> None:
        mod = _load()
        broken = mod.ExperimentPlan(
            flag_name="checkout_cta",
            hypothesis="Buy now increases checkout clicks.",
            metric_event="signup_completed",
            variants=("a", "b"),
        )
        errors = " ".join(mod.validate_plan(broken))
        self.assertIn("metric/goal mismatch", errors)

    def test_stable_id_is_reused_and_prefixed(self) -> None:
        mod = _load()
        first = mod.mint_stable_visitor_id(None, prefix="visitor-")
        self.assertTrue(first.startswith("visitor-"))
        self.assertEqual(mod.mint_stable_visitor_id(first, prefix="visitor-"), first)
        second = mod.mint_stable_visitor_id(None, prefix="visitor-")
        self.assertNotEqual(first, second)
        self.assertTrue(
            mod.same_identifier_for_exposure_and_conversion(first, first)
        )
        self.assertFalse(
            mod.same_identifier_for_exposure_and_conversion(first, second)
        )


class SnakeCaseMetricTest(unittest.TestCase):
    def test_snake_case_metric_matches_plain_words_in_hypothesis(self) -> None:
        from templates.pre_registered_experiment import ExperimentPlan, validate_plan
        plan = ExperimentPlan(flag_name="f", hypothesis="A 3-field signup form gets more people to submit", metric_event="signup_submit",
                              variants=("a", "b"), identifier_prefix="synth-")
        self.assertEqual(validate_plan(plan), [])  # snake_case metric_event vs plain-word hypothesis


if __name__ == "__main__":
    unittest.main()
