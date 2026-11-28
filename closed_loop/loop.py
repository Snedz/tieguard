"""Propose next variant after Bayesian read; human token required to apply flag changes."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Union

from closed_loop.bayesian import beta_binomial_win_probability
from closed_loop.flagsmith_results import FlagsmithResultsClient, VariationStats

ApproveToken = str


@dataclass
class VariantProposal:
    winning_key: str
    control_key: str
    win_probability: float
    recommended_action: str
    next_variant_key: str
    detail: Dict[str, Any]

    def to_json_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DryRunFlagChange:
    dry_run: bool
    action: str
    payload: Dict[str, Any]


class ClosedLoopEngine:
    def __init__(
        self,
        results_client: FlagsmithResultsClient,
        *,
        win_threshold: float = 0.95,
        min_exposures_per_arm: int = 100,
    ) -> None:
        self.results_client = results_client
        self.win_threshold = win_threshold
        self.min_exposures_per_arm = min_exposures_per_arm

    def load_stats(
        self,
        environment_api_key: str,
        *,
        feature_id: Optional[int] = None,
        feature_name: Optional[str] = None,
        experiment_id: Optional[int] = None,
    ) -> List[VariationStats]:
        return self.results_client.get_experiment_results(
            environment_api_key,
            feature_id=feature_id,
            feature_name=feature_name,
            experiment_id=experiment_id,
        )

    def propose_next_variant(
        self,
        stats: List[VariationStats],
        *,
        control_key: Optional[str] = None,
    ) -> VariantProposal:
        if not stats:
            raise ValueError("no variation stats")
        control_key = control_key or stats[0].key
        control = next((s for s in stats if s.key == control_key), stats[0])
        variants = [s for s in stats if s.key != control.key]
        if not variants:
            raise ValueError("need at least one non-control variant")

        best: Optional[tuple[VariationStats, float]] = None
        for var in variants:
            p = beta_binomial_win_probability(
                control.conversions,
                control.exposures,
                var.conversions,
                var.exposures,
            )
            if best is None or p > best[1]:
                best = (var, p)

        assert best is not None
        leader, prob = best
        sample_ok = (
            control.exposures >= self.min_exposures_per_arm
            and leader.exposures >= self.min_exposures_per_arm
        )

        if prob >= self.win_threshold and sample_ok:
            action = "promote_winner_as_default"
            next_key = leader.key
        else:
            # Anything short of the pre-registered bar is a "not yet": keep the experiment running.
            action = "continue_experiment"
            next_key = leader.key

        return VariantProposal(
            winning_key=leader.key,
            control_key=control.key,
            win_probability=prob,
            recommended_action=action,
            next_variant_key=next_key,
            detail={
                "control": asdict(control),
                "leader": asdict(leader),
                "sample_ok": sample_ok,
                "win_threshold": self.win_threshold,
            },
        )

    def apply_flag_change(
        self,
        proposal: VariantProposal,
        *,
        feature_key: str,
        approve_token: Optional[ApproveToken] = None,
        execute_fn: Optional[Any] = None,
    ) -> Union[DryRunFlagChange, Dict[str, Any]]:
        """Without approve_token, return dry-run payload only (human gate)."""
        payload = {
            "feature_key": feature_key,
            "action": proposal.recommended_action,
            "set_default_variation": proposal.next_variant_key,
            "win_probability": proposal.win_probability,
        }
        if not approve_token:
            return DryRunFlagChange(dry_run=True, action="flag_update", payload=payload)
        if execute_fn is None:
            raise ValueError("execute_fn required when approve_token is set")
        return execute_fn(payload)