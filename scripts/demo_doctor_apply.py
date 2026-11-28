#!/usr/bin/env python3
"""Apply one TieGuard finding behind a human token on a labelled fixture.

This is a scratch demonstration, not a live Flagsmith write. The default
execute path acknowledges the recommendation and sets wrote_flagsmith=False.
Does not print token values.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from closed_loop.guard_checks import apply_doctor_fix, diagnose
from closed_loop.flagsmith_results import VariationStats
from closed_loop.human_gate import DryRunResult


def _fixture_stats() -> list[VariationStats]:
    # Balanced exposures so this run isolates a metric/goal mismatch, not SRM.
    return [
        VariationStats(key="control", exposures=600, conversions=72),
        VariationStats(key="variant_b", exposures=600, conversions=108),
    ]


def run(*, approve_token: str | None) -> dict:
    hypothesis = "Shorter checkout CTA copy should raise checkout clicks"
    metric_event = "signup_completed"
    findings = diagnose(
        _fixture_stats(),
        expected_weights={"control": 50, "variant_b": 50},
        hypothesis_text=hypothesis,
        metric_name="signup_completed",
        metric_event=metric_event,
        looks=1,
        min_exposures=500,
        planned_looks=1,
    )
    mismatch = next((f for f in findings if f.code == "metric_goal_mismatch"), None)
    if mismatch is None:
        raise SystemExit("fixture did not raise metric_goal_mismatch")

    without = apply_doctor_fix(mismatch)
    with_token = apply_doctor_fix(mismatch, approve_token=approve_token)

    def _gate_view(result: object) -> dict:
        if isinstance(result, DryRunResult):
            return {
                "dry_run": True,
                "wrote_flagsmith": False,
                "action": result.action,
                "approve_token_present": False,
            }
        return {
            "dry_run": False,
            "wrote_flagsmith": bool(result.get("wrote_flagsmith", False)),
            "applied": bool(result.get("applied", False)),
            "action": result.get("action"),
            "reason": result.get("reason"),
            "approve_token_present": True,
        }

    return {
        "traffic_label": "synthetic_test_traffic",
        "not_real_users": True,
        "source": "labelled_fixture_not_live_flagsmith",
        "hypothesis": hypothesis,
        "metric_event": metric_event,
        "finding": mismatch.to_dict(),
        "without_token": _gate_view(without),
        "with_token": _gate_view(with_token),
        "note": "Human token is required to leave dry-run. The default execute path does not write Flagsmith.",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Demo one doctor fix behind a human token (no Flagsmith write).")
    parser.add_argument(
        "--output",
        default=str(ROOT / "EVIDENCE" / "doctor_apply_metric_mismatch_round5_2026-11-24.log"),
        help="JSON log path",
    )
    parser.add_argument(
        "--token",
        default="local-demo-human-yes",
        help="Local demo approve token (not a Flagsmith secret; never printed).",
    )
    args = parser.parse_args()
    record = run(approve_token=args.token)
    dest = Path(args.output)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    # Print only non-secret status.
    print(
        json.dumps(
            {
                "wrote": str(dest),
                "finding": record["finding"]["code"],
                "without_token_dry_run": record["without_token"]["dry_run"],
                "with_token_wrote_flagsmith": record["with_token"]["wrote_flagsmith"],
                "source": record["source"],
            },
            indent=2,
        )
    )
    if record["with_token"]["wrote_flagsmith"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
