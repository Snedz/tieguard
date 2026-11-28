#!/usr/bin/env python3
"""Show the pre-registration gate refusing a sloppy plan, then accepting a good one (no network).

    python3 scripts/prereg_refusal.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from templates.pre_registered_experiment import ExperimentPlan, validate_plan  # noqa: E402

bad = ExperimentPlan(flag_name="Signup form", hypothesis="A 3-field form gets more signups", metric_event="",
                     variants=("six_field", "three_field"), identifier_prefix="uuid-per-request-")
good = ExperimentPlan(flag_name="Signup form", hypothesis="A 3-field signup form gets more people to submit than the 6-field form",
                      metric_event="signup_submit", variants=("six_field", "three_field"), identifier_prefix="synth-")
for name, plan in (("sloppy plan", bad), ("pre-registered plan", good)):
    problems = validate_plan(plan)
    print(f"{name}: {'REFUSED' if problems else 'ready for traffic'}")
    for p in problems:
        print(f"  - {p}")
