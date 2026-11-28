"""TieGuard — diagnose classic experiment-setup mistakes.

Four checks, each with a proposed fix. Any fix that would change Flagsmith
state still requires a human approve token (same gate as rollout). Diagnosis
alone never writes.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

from closed_loop.flagsmith_results import VariationStats
from closed_loop.human_gate import DryRunResult, with_human_gate

# Sample-ratio mismatch is a hard veto, so it uses the strict convention (p < 0.001, as in the
# experimentation literature): a healthy 50/50 split should veto about 1 run in 1000, not 1 in 20.
# Chi-square critical values at p = 0.001 for 1..5 degrees of freedom (2..6 arms).
_SRM_CRITICAL = {1: 10.828, 2: 13.816, 3: 16.266, 4: 18.467, 5: 20.515}
SRM_CHI2_CUTOFF = _SRM_CRITICAL[1]  # two arms; see srm_cutoff() for more arms


def srm_cutoff(n_arms: int) -> float:
    return _SRM_CRITICAL.get(max(1, n_arms - 1), _SRM_CRITICAL[5] + 2.0 * (n_arms - 6))
# Used only as a labelled rule of thumb for required n, not a published power calc.
MDE_DEFAULT = 0.05


@dataclass
class DoctorFinding:
    code: str
    title: str
    severity: str
    evidence: Dict[str, Any]
    proposed_fix: Dict[str, Any]
    requires_human_yes: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _chi_square_srm(observed: List[int], expected_weights: List[float]) -> float:
    total = float(sum(observed))
    if total <= 0 or not observed or not expected_weights:
        return 0.0
    weight_sum = float(sum(expected_weights)) or 1.0
    chi = 0.0
    for obs, w in zip(observed, expected_weights):
        exp = total * (float(w) / weight_sum)
        if exp > 0:
            chi += (obs - exp) ** 2 / exp
    return chi


def _rule_of_thumb_n_per_arm(baseline: float, mde: float) -> int:
    """Normal-approx n per arm for a two-proportion test (labelled rule of thumb)."""
    p = min(max(baseline, 0.01), 0.99)
    d = max(abs(mde), 0.005)
    n = 16.0 * p * (1.0 - p) / (d * d)
    return max(int(n), 1)


def _metric_tokens(text: str) -> set[str]:
    import re

    words = {w.lower() for w in re.findall(r"[a-zA-Z]{3,}", text or "")}
    stop = {"the", "and", "for", "with", "that", "this", "from", "increase", "should", "will"}
    return words - stop


def diagnose(
    stats: List[VariationStats],
    *,
    expected_weights: Optional[Dict[str, float]] = None,
    hypothesis_text: str = "",
    metric_name: str = "",
    metric_event: str = "",
    looks: int = 1,
    min_exposures: int = 500,
    baseline_rate: Optional[float] = None,
    mde: float = MDE_DEFAULT,
    planned_looks: int = 1,
) -> List[DoctorFinding]:
    """Return findings for the four classic setup mistakes. Empty list = none raised."""
    findings: List[DoctorFinding] = []
    if not stats:
        return findings

    expected_weights = expected_weights or {s.key: 1.0 for s in stats}
    observed = [int(s.exposures) for s in stats]
    weights = [float(expected_weights.get(s.key, 1.0)) for s in stats]
    chi = _chi_square_srm(observed, weights)
    cutoff = srm_cutoff(len(stats))
    if chi >= cutoff:
        findings.append(
            DoctorFinding(
                code="sample_ratio_mismatch",
                title="Sample ratio mismatch",
                severity="error",
                evidence={
                    "observed_exposures": {s.key: s.exposures for s in stats},
                    "expected_weights": expected_weights,
                    "chi_square": round(chi, 4),
                    "cutoff": cutoff,
                    "p_value_threshold": 0.001,
                },
                proposed_fix={
                    "action": "do_not_promote",
                    "reason": "Assignment is off the planned split; do not read the lift as causal until assignment is fixed.",
                    "steps": [
                        "Check the Flagsmith multivariate weights and experiment rollout.",
                        "Pause or continue only after the ratio is repaired; do not promote.",
                    ],
                },
            )
        )

    total_n = sum(s.exposures for s in stats)
    control = next((s for s in stats if s.key == "control"), stats[0])
    rate = baseline_rate
    if rate is None and control.exposures:
        rate = control.conversions / float(control.exposures)
    required = _rule_of_thumb_n_per_arm(rate or 0.1, mde)
    below_min = any(s.exposures < min_exposures for s in stats)
    below_rule = any(s.exposures < required for s in stats)
    # The pre-registered minimum is the gate. The rule of thumb is labelled
    # evidence and only raises its own finding when min_exposures itself is below it
    # and observed n is also below the rule of thumb.
    underpowered = below_min or (below_rule and min_exposures < required and min(s.exposures for s in stats) < required and below_min)
    if below_min:
        findings.append(
            DoctorFinding(
                code="underpowered_sample_size",
                title="Underpowered sample size",
                severity="warn",
                evidence={
                    "min_exposures_per_arm": min_exposures,
                    "rule_of_thumb_n_per_arm": required,
                    "mde": mde,
                    "baseline_rate": rate,
                    "observed": {s.key: s.exposures for s in stats},
                    "rule_of_thumb_label": "labelled approximation, not a published power table",
                },
                proposed_fix={
                    "action": "continue_experiment",
                    "reason": "Do not stop or promote until each arm reaches the planned minimum sample.",
                },
            )
        )

    peeked = looks > planned_looks or (looks > 1 and any(s.exposures < min_exposures for s in stats))
    if peeked:
        findings.append(
            DoctorFinding(
                code="peeking_early_stopping",
                title="Peeking / early stopping",
                severity="warn",
                evidence={
                    "looks": looks,
                    "planned_looks": planned_looks,
                    "min_exposures_per_arm": min_exposures,
                    "total_exposures": total_n,
                },
                proposed_fix={
                    "action": "hold_to_pre_registered_sample",
                    "reason": "Unplanned peeks inflate false positives. Wait for the pre-registered sample or threshold.",
                },
            )
        )

    metric_blob = f"{metric_name} {metric_event}".strip()
    if hypothesis_text and metric_blob:
        h_tok = _metric_tokens(hypothesis_text)
        m_tok = _metric_tokens(metric_blob)
        # Goal-mismatch cues: money vs engagement, etc.
        money = {"revenue", "purchase", "checkout", "pay", "payment", "order", "cart"}
        vanity = {"pageview", "pageviews", "impression", "impressions", "session", "sessions", "visit", "visits"}
        h_money = bool(h_tok & money)
        m_vanity = bool(m_tok & vanity)
        overlap = h_tok & m_tok
        if (h_money and m_vanity) or (not overlap and h_tok and m_tok):
            findings.append(
                DoctorFinding(
                    code="metric_goal_mismatch",
                    title="Metric / goal mismatch",
                    severity="error" if (h_money and m_vanity) else "warn",
                    evidence={
                        "hypothesis": hypothesis_text,
                        "metric_name": metric_name,
                        "metric_event": metric_event,
                        "shared_words": sorted(overlap),
                    },
                    proposed_fix={
                        "action": "choose_metric_that_matches_the_hypothesis",
                        "reason": "The success metric does not match the stated goal. Create or select a metric that measures that goal before starting or closing.",
                    },
                )
            )

    return findings


def apply_doctor_fix(
    finding: DoctorFinding,
    *,
    approve_token: Optional[str] = None,
    execute_fn=None,
) -> DryRunResult | Dict[str, Any]:
    """Human-gated apply. Default execute is a no-write acknowledgement of the recommendation."""
    payload = {
        "code": finding.code,
        "action": finding.proposed_fix.get("action"),
        "proposed_fix": finding.proposed_fix,
    }

    def _default() -> Dict[str, Any]:
        return {
            "applied": False,
            "wrote_flagsmith": False,
            "code": finding.code,
            "action": finding.proposed_fix.get("action"),
            "reason": "doctor fixes are recommendations; Flagsmith is not changed unless a specific execute_fn writes",
        }

    return with_human_gate(
        "apply_doctor_fix",
        payload,
        execute_fn or _default,
        approve_token=approve_token,
    )
