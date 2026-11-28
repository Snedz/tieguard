#!/usr/bin/env python3
"""Copyable experiment-setup template: pre-register the metric and keep a stable visitor id.

This is a takeaway from TieGuard (Toggle Wars, Track 02). Copy the file,
fill in ``EXAMPLE_PLAN`` (or construct your own ``ExperimentPlan``), and call
``validate_plan`` *before* you send any traffic.

It does not import the rest of this repo and does not talk to Flagsmith on
import. It never prints secrets.

Why this exists:

- A fresh identifier on every request can look like a healthy 50/50 split
  while no visitor has a consistent experience (unstable id).
- Tracking a different event than the hypothesis is a metric/goal mismatch.
- Starting traffic before the success event is chosen is how exposures rise
  while conversions stay flat.
- Decide the minimum exposures per arm up front. Looking early is peeking.

The example names below are illustrations, not live Flagsmith writes and not
real users.
"""
from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from typing import List, Optional, Sequence, Tuple

# Demo traffic in this repo uses a synth-* prefix and is labelled synthetic.
# In a real app, persist the visitor id in a cookie, device store, or account id.
DEFAULT_ID_PREFIX = "visitor-"


@dataclass(frozen=True)
class ExperimentPlan:
    flag_name: str
    hypothesis: str
    metric_event: str
    variants: Tuple[str, ...]
    identifier_prefix: str = DEFAULT_ID_PREFIX
    min_exposures_per_arm: int = 500


EXAMPLE_PLAN = ExperimentPlan(
    flag_name="checkout_cta",
    hypothesis=(
        "Changing the checkout button from 'Complete purchase' to 'Buy now' "
        "increases checkout_completed events."
    ),
    metric_event="checkout_completed",
    variants=("complete_purchase", "buy_now"),
    identifier_prefix=DEFAULT_ID_PREFIX,
    min_exposures_per_arm=500,
)


def mint_stable_visitor_id(existing: Optional[str], prefix: str = DEFAULT_ID_PREFIX) -> str:
    """Reuse a persisted identifier. Only mint when the visitor has none yet.

    Never call this with ``existing=None`` on every request for the same person.
    """
    if existing:
        return existing
    return f"{prefix}{secrets.token_hex(8)}"


def _tokens(text: str) -> set[str]:
    words = {w.lower() for w in re.findall(r"[a-zA-Z0-9]{3,}", text or "")}
    stop = {
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "increase",
        "increases",
        "should",
        "will",
        "changing",
        "button",
    }
    return words - stop


def validate_plan(plan: ExperimentPlan) -> List[str]:
    """Return human-readable problems. An empty list means the plan is ready for traffic."""
    errors: List[str] = []
    if not (plan.flag_name or "").strip():
        errors.append("flag_name must be set before any traffic.")
    if not (plan.hypothesis or "").strip():
        errors.append("hypothesis must be written down in one sentence before any traffic.")
    if not (plan.metric_event or "").strip():
        errors.append("metric_event must be pre-registered (named) before any traffic.")
    if len(plan.variants) < 2:
        errors.append("variants must include at least two values (start multivariate).")
    if not (plan.identifier_prefix or "").strip():
        errors.append(
            "identifier_prefix must be set; a random id per request looks like a healthy split with meaningless results."
        )
    if "uuid-per-request" in (plan.identifier_prefix or "").lower():
        errors.append(
            "identifier_prefix must be stable across requests for the same visitor, not uuid-per-request."
        )
    if plan.min_exposures_per_arm < 1:
        errors.append("min_exposures_per_arm must be a positive pre-registered floor.")
    if plan.metric_event and plan.hypothesis:
        event_tokens = _tokens(plan.metric_event.replace("-", "_"))
        hypo_tokens = _tokens(plan.hypothesis.replace("-", "_"))
        if event_tokens and event_tokens.isdisjoint(hypo_tokens):
            errors.append(
                f"metric_event {plan.metric_event!r} does not appear in the hypothesis; "
                "that is a metric/goal mismatch. Align them before sending traffic."
            )
    return errors


def plan_is_ready(plan: ExperimentPlan) -> bool:
    return not validate_plan(plan)


def same_identifier_for_exposure_and_conversion(
    exposure_id: str, conversion_id: str
) -> bool:
    """Flagsmith events only line up when both calls use the same identifier."""
    return bool(exposure_id) and exposure_id == conversion_id


def main(argv: Optional[Sequence[str]] = None) -> int:
    # argv reserved so a copied file can grow a CLI later without changing the contract.
    _ = argv
    problems = validate_plan(EXAMPLE_PLAN)
    if problems:
        for line in problems:
            print(line)
        return 1
    print(
        "Plan is ready. Pre-registered metric:"
        f" {EXAMPLE_PLAN.metric_event}. Min exposures/arm: {EXAMPLE_PLAN.min_exposures_per_arm}."
    )
    print("Mint one stable id per visitor and reuse it for exposure and conversion.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
