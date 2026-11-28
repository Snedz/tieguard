"""Closed-loop experimentation agent — hypothesis → Flagsmith → results → next variant."""
from __future__ import annotations

import os
from typing import Any, Callable, Dict, List, Optional

from closed_loop.flagsmith_results import FlagsmithResultsClient
from closed_loop.loop import ClosedLoopEngine
from closed_loop.guard_checks import diagnose
from closed_loop.management_client import (
    FlagsmithManagementClient,
    HypothesisInput,
)

HttpGet = Callable[[str, dict], tuple[int, object]]


def default_hypothesis() -> HypothesisInput:
    return HypothesisInput(
        project_id=int(os.environ.get("FLAGSMITH_PROJECT_ID", "1")),
        environment_api_key=os.environ.get("FLAGSMITH_ENV_KEY", "env-demo"),
        feature_name="Checkout CTA",
        feature_key="checkout_cta",
        hypothesis="Shorter CTA copy increases checkout clicks",
        variations=[
            {"key": "control", "value": "Complete purchase", "weightPercent": 50},
            {"key": "variant_b", "value": "Buy now", "weightPercent": 50},
        ],
        metric={
            "name": "checkout_click",
            "event_key": "checkout_click",
            "expected_direction": "increase",
        },
        rollout_percentage=100,
        identifier_prefix="synth-",
    )


class ClosedLoopExperimentAgent:
    """Track 02 agent: plan/create (gated) → read results → propose rollout (gated)."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_token: str | None = None,
        http_get: Optional[HttpGet] = None,
        http_request: Optional[Any] = None,
        win_threshold: float = 0.95,
        min_exposures: int = 500,
    ) -> None:
        self.base_url = (base_url or os.environ.get("FLAGSMITH_API_URL", "http://127.0.0.1:8000")).rstrip(
            "/"
        )
        token = api_token if api_token is not None else os.environ.get("FLAGSMITH_API_TOKEN", "")
        if http_request is None and os.environ.get("FLAGSMITH_TRANSPORT", "").lower() == "cli":
            from closed_loop.flagsmith_cli import make_cli_http_request

            http_request = make_cli_http_request(self.base_url, os.environ.get("FLAGSMITH_CLI_API_KEY", ""))
        self.management = FlagsmithManagementClient(
            self.base_url, token, http_request=http_request
        )
        self.results = FlagsmithResultsClient(
            self.base_url, token, http_get=http_get
        )
        self.engine = ClosedLoopEngine(
            self.results, win_threshold=win_threshold, min_exposures_per_arm=min_exposures
        )

    def author_experiment(
        self,
        hypothesis: HypothesisInput,
        *,
        create_approve_token: str | None = None,
    ) -> Dict[str, Any]:
        """Plan + optional gated create steps (feature, metric, experiment)."""
        plan = self.management.plan_experiment(hypothesis)
        out: Dict[str, Any] = {
            "plan": plan.to_dict(),
            "steps": [],
        }
        warehouse = self.management.ensure_warehouse(
            hypothesis, approve_token=create_approve_token
        )
        out["steps"].append(_step(warehouse, "ensure_warehouse"))
        feature = self.management.create_feature(
            hypothesis, approve_token=create_approve_token
        )
        out["steps"].append(_step(feature, "create_feature"))
        metric = self.management.create_metric(
            hypothesis, approve_token=create_approve_token
        )
        out["steps"].append(_step(metric, "create_metric"))

        feature_id = _id_from_result(feature, create_approve_token, default=1)
        metric_id = _id_from_result(metric, create_approve_token, default=1)
        options = []
        control_value = None
        if isinstance(feature, dict):
            options = list(feature.get("multivariate_options") or [])
            control_value = feature.get("control_value")
        experiment = self.management.create_experiment(
            hypothesis,
            feature_id=feature_id,
            metric_id=metric_id,
            approve_token=create_approve_token,
            multivariate_options=options,
            control_value=control_value,
        )
        out["steps"].append(_step(experiment, "create_experiment"))
        # Dry-run still posts a start step (placeholder id) so the gate is visible.
        experiment_id = _id_from_result(experiment, create_approve_token, default=1)
        started = self.management.start_experiment(
            hypothesis.environment_api_key,
            experiment_id,
            approve_token=create_approve_token,
        )
        out["steps"].append(_step(started, "start_experiment"))
        out["experiment_id"] = None if create_approve_token is None else experiment_id
        out["create_approve_token_required"] = create_approve_token is None
        return out

    def close_loop(
        self,
        environment_api_key: str,
        *,
        feature_key: str,
        feature_name: str | None = None,
        experiment_id: int | None = None,
        project_id: int | None = None,
        control_key: str = "control",
        rollout_approve_token: str | None = None,
        mock_stats: Optional[List[dict]] = None,
        hypothesis_text: str = "",
        metric_name: str = "",
        metric_event: str = "",
        stable_identifier: str = "",
        expected_weights: Optional[Dict[str, float]] = None,
        looks: int = 1,
    ) -> Dict[str, Any]:
        """Read experiment results → Bayesian proposal → gated flag change."""
        results_meta: dict = {}
        if mock_stats is not None:
            from closed_loop.flagsmith_results import parse_variation_results

            stats = parse_variation_results(mock_stats)
        else:
            try:
                stats = self.engine.load_stats(
                    environment_api_key,
                    feature_name=feature_name or feature_key,
                    experiment_id=experiment_id,
                )
            except (RuntimeError, ValueError) as exc:
                return {
                    "stats_count": 0,
                    "results_error": str(exc),
                    "proposal": None,
                    "rollout": None,
                    "rollout_approve_token_required": rollout_approve_token is None,
                    "note": "Live results were empty or unreadable; authoring may still have succeeded.",
                }
            results_meta = dict(getattr(self.results, "last_meta", {}) or {})
        proposal = self.engine.propose_next_variant(stats, control_key=control_key)
        pid = int(project_id or os.environ.get("FLAGSMITH_PROJECT_ID", "1"))

        missing: list[str] = []
        if not str(metric_event or metric_name or "").strip():
            missing.append("pre_registered_metric")
        if not str(stable_identifier or "").strip():
            missing.append("stable_identifier")
        preregister_gate = {"ok": not missing, "missing": missing}
        # Run the guard checks BEFORE any write: an error finding vetoes a promote.
        findings = diagnose(
            stats,
            expected_weights=expected_weights,
            hypothesis_text=hypothesis_text,
            metric_name=metric_name,
            metric_event=metric_event,
            looks=looks,
            min_exposures=self.engine.min_exposures_per_arm,
        )
        guard_errors = [f.code for f in findings if f.severity == "error"]
        write_actions = {"promote_winner_as_default"}
        blocked_promote = bool((missing or guard_errors) and proposal.recommended_action in write_actions)
        if blocked_promote:
            from dataclasses import replace

            blocked_reason = "preregister_gate" if missing else "guard_check_error"
            proposal = replace(
                proposal,
                recommended_action="do_not_promote",
                detail={
                    **(proposal.detail or {}),
                    "preregister_gate": preregister_gate,
                    "guard_errors": guard_errors,
                    "blocked_promote": True,
                },
            )
            rollout = {
                "dry_run": True,
                "action": "do_not_promote",
                "payload": {"reason": blocked_reason, "missing": missing, "guard_errors": guard_errors},
                "applied": False,
            }
        else:

            def _execute(_payload: dict) -> dict:
                # Already gated by apply_flag_change; do not wrap a second token check.
                return self.management.execute_proposal(
                    environment_api_key=environment_api_key,
                    project_id=pid,
                    feature_name=feature_name or feature_key,
                    variant_key=proposal.winning_key,
                    action=proposal.recommended_action,
                )

            dry = self.engine.apply_flag_change(
                proposal,
                feature_key=feature_key,
                approve_token=rollout_approve_token,
                execute_fn=_execute,
            )
            if hasattr(dry, "dry_run"):
                rollout = {
                    "dry_run": dry.dry_run,
                    "action": dry.action,
                    "payload": dry.payload,
                }
            else:
                rollout = {"dry_run": False, "result": dry}
        return {
            "stats_count": len(stats),
            "proposal": proposal.to_json_dict(),
            "rollout": rollout,
            "rollout_approve_token_required": rollout_approve_token is None,
            "preregister_gate": preregister_gate,
            "results_meta": results_meta,
            "doctor": [f.to_dict() for f in findings],
        }

    def run_pipeline(
        self,
        hypothesis: HypothesisInput | None = None,
        *,
        create_approve_token: str | None = None,
        rollout_approve_token: str | None = None,
        mock_results: Optional[List[dict]] = None,
    ) -> Dict[str, Any]:
        hyp = hypothesis or default_hypothesis()
        author = self.author_experiment(hyp, create_approve_token=create_approve_token)
        experiment_id = author.get("experiment_id")
        if experiment_id is None:
            experiment_id = _experiment_id_from_steps(author.get("steps") or [])
        close = self.close_loop(
            hyp.environment_api_key,
            feature_key=hyp.feature_key,
            feature_name=hyp.feature_name,
            experiment_id=experiment_id,
            project_id=hyp.project_id,
            rollout_approve_token=rollout_approve_token,
            mock_stats=mock_results,
            hypothesis_text=hyp.hypothesis,
            metric_name=(hyp.metric or {}).get("name") or "",
            metric_event=(hyp.metric or {}).get("event_key") or "",
            stable_identifier=getattr(hyp, "identifier_prefix", "") or "",
            expected_weights={
                str(v.get("key")): float(v.get("weightPercent") or 1)
                for v in (hyp.variations or [])
                if v.get("key")
            } or None,
        )
        return {
            "base_url": self.base_url,
            "hypothesis": hyp.to_dict(),
            "author": author,
            "close_loop": close,
        }


def _step(result: Any, name: str) -> dict[str, Any]:
    from closed_loop.human_gate import DryRunResult

    if isinstance(result, DryRunResult):
        return {"step": name, **result.to_dict()}
    if isinstance(result, dict):
        return {"step": name, "dry_run": False, "response": result}
    return {"step": name, "dry_run": False, "response": result}


def _id_from_result(
    result: Any, approve_token: str | None, *, default: int
) -> int:
    from closed_loop.human_gate import DryRunResult

    if isinstance(result, DryRunResult) or approve_token is None:
        return default
    if isinstance(result, dict) and "id" in result:
        return int(result["id"])
    return default


def _experiment_id_from_steps(steps: List[dict[str, Any]]) -> int | None:
    for step in steps:
        if not isinstance(step, dict):
            continue
        if step.get("step") not in {"create_experiment", "start_experiment"}:
            continue
        resp = step.get("response") or step.get("payload") or {}
        if isinstance(resp, dict) and resp.get("id") is not None:
            return int(resp["id"])
        if isinstance(resp, dict) and resp.get("experiment_id") is not None:
            return int(resp["experiment_id"])
    return None
