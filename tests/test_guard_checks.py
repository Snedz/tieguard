"""TieGuard — four classic setup checks, gated fixes."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from closed_loop.guard_checks import apply_doctor_fix, diagnose
from closed_loop.flagsmith_results import VariationStats
from closed_loop.human_gate import DryRunResult


def _stats(control_n=600, variant_n=600, control_c=72, variant_c=108):
    return [
        VariationStats(key="control", conversions=control_c, exposures=control_n),
        VariationStats(key="variant_b", conversions=variant_c, exposures=variant_n),
    ]


class ExperimentDoctorTest(unittest.TestCase):
    def test_srm_on_unequal_exposures(self) -> None:
        findings = diagnose(_stats(control_n=800, variant_n=200), expected_weights={"control": 50, "variant_b": 50})
        codes = [f.code for f in findings]
        self.assertIn("sample_ratio_mismatch", codes)
        srm = next(f for f in findings if f.code == "sample_ratio_mismatch")
        self.assertEqual(srm.proposed_fix["action"], "do_not_promote")
        self.assertGreaterEqual(srm.evidence["chi_square"], 10.828)

    def test_balanced_split_is_not_srm(self) -> None:
        findings = diagnose(_stats(600, 600), expected_weights={"control": 50, "variant_b": 50}, min_exposures=500)
        self.assertNotIn("sample_ratio_mismatch", [f.code for f in findings])

    def test_underpowered_sample(self) -> None:
        findings = diagnose(_stats(80, 80, 8, 10), min_exposures=500)
        self.assertIn("underpowered_sample_size", [f.code for f in findings])
        finding = next(f for f in findings if f.code == "underpowered_sample_size")
        self.assertEqual(finding.proposed_fix["action"], "continue_experiment")

    def test_peeking_early(self) -> None:
        findings = diagnose(_stats(80, 80, 8, 10), looks=5, planned_looks=1, min_exposures=500)
        self.assertIn("peeking_early_stopping", [f.code for f in findings])

    def test_metric_goal_mismatch(self) -> None:
        findings = diagnose(
            _stats(),
            hypothesis_text="Shorter CTA copy increases checkout revenue",
            metric_name="page_view",
            metric_event="pageview",
        )
        self.assertIn("metric_goal_mismatch", [f.code for f in findings])
        finding = next(f for f in findings if f.code == "metric_goal_mismatch")
        self.assertEqual(finding.severity, "error")

    def test_matching_metric_is_clean(self) -> None:
        findings = diagnose(
            _stats(),
            hypothesis_text="Shorter CTA copy increases checkout clicks",
            metric_name="checkout_click",
            metric_event="checkout_click",
            min_exposures=500,
        )
        self.assertNotIn("metric_goal_mismatch", [f.code for f in findings])
        self.assertNotIn("sample_ratio_mismatch", [f.code for f in findings])
        self.assertNotIn("underpowered_sample_size", [f.code for f in findings])
        self.assertNotIn("peeking_early_stopping", [f.code for f in findings])

    def test_apply_fix_dry_run_without_token(self) -> None:
        findings = diagnose(_stats(800, 200), expected_weights={"control": 50, "variant_b": 50})
        srm = next(f for f in findings if f.code == "sample_ratio_mismatch")
        result = apply_doctor_fix(srm)
        self.assertIsInstance(result, DryRunResult)
        self.assertEqual(result.action, "apply_doctor_fix")

    def test_apply_fix_with_token_does_not_write_by_default(self) -> None:
        findings = diagnose(_stats(800, 200), expected_weights={"control": 50, "variant_b": 50})
        srm = next(f for f in findings if f.code == "sample_ratio_mismatch")
        result = apply_doctor_fix(srm, approve_token="human-yes")
        self.assertFalse(result["wrote_flagsmith"])
        self.assertEqual(result["action"], "do_not_promote")


if __name__ == "__main__":
    unittest.main()
