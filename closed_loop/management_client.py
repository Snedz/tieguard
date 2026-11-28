"""Flagsmith Management API — experiment authoring with human gates (stdlib only).

Paths and payloads were checked against self-hosted Flagsmith 2.291.0:
- Conversion metrics live at /experiment-metrics/ (not /metrics/, which is dashboard stats).
- Metric.definition is {"version": 1, "event": "<event name>"}.
- Experiment create requires experiment_rollout with feature_state_value and
  multivariate_feature_state_values (option ids).
- Variant key "control" is reserved; the control arm is the feature initial_value.
- Self-hosted event store is warehouse_type "postgres" with
  config {"source": "flagsmith_database"}. Type "flagsmith" leaves config
  null and POST /api/v1/events returns 404.
- Start an experiment with POST .../experiments/{id}/start/.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Any, Callable, List, Optional

from closed_loop.human_gate import DryRunResult, with_human_gate

HttpRequest = Callable[[str, str, dict, dict | None], tuple[int, object]]

# Flagsmith API rejects this as a multivariate option key; it is the default arm.
CONTROL_VARIANT_KEY = "control"


@dataclass
class HypothesisInput:
    project_id: int
    environment_api_key: str
    feature_name: str
    feature_key: str
    hypothesis: str
    variations: List[dict[str, Any]] = field(default_factory=list)
    metric: dict[str, str] = field(default_factory=dict)
    rollout_percentage: int = 100
    # Declared visitor/device id prefix. Required to promote; not a Flagsmith field.
    identifier_prefix: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class ExperimentPlan:
    feature_payload: dict[str, Any]
    metric_payload: dict[str, Any]
    experiment_payload: dict[str, Any]
    sdk_checklist: List[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _default_http(
    method: str, url: str, headers: dict, body: dict | None
) -> tuple[int, object]:
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers = {**headers, "Content-Type": "application/json"}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode()
            try:
                return resp.status, json.loads(raw)
            except json.JSONDecodeError:
                return resp.status, raw[:500]
    except urllib.error.HTTPError as exc:
        err = exc.read().decode(errors="replace")[:800]
        try:
            return exc.code, json.loads(err)
        except json.JSONDecodeError:
            return exc.code, {"error": err}
    except urllib.error.URLError as exc:
        return 0, {"error": str(exc.reason)}


def control_variation(hypothesis: HypothesisInput) -> dict[str, Any]:
    for row in hypothesis.variations:
        if str(row.get("key") or "") == CONTROL_VARIANT_KEY:
            return row
    if hypothesis.variations:
        return hypothesis.variations[0]
    return {"key": CONTROL_VARIANT_KEY, "value": "control", "weightPercent": 50}


def variant_variations(hypothesis: HypothesisInput) -> List[dict[str, Any]]:
    return [
        row
        for row in hypothesis.variations
        if str(row.get("key") or "") != CONTROL_VARIANT_KEY
    ]


def metric_direction(hypothesis: HypothesisInput) -> str:
    raw = (hypothesis.metric.get("expected_direction") or "increase").lower()
    if raw in {"decrease", "down"}:
        return "down"
    return "up"


class FlagsmithManagementClient:
    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        api_token: str = "",
        *,
        http_request: Optional[HttpRequest] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_token = api_token
        self._http = http_request or _default_http

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_token:
            headers["Authorization"] = f"Token {self.api_token}"
        return headers

    def _api(self, path: str) -> str:
        path = path if path.startswith("/") else f"/{path}"
        return f"{self.base_url}/api/v1{path}"

    def _request(self, method: str, url: str, body: dict | None = None) -> tuple[int, object]:
        return self._http(method, url, self._headers(), body)

    def plan_experiment(self, hypothesis: HypothesisInput) -> ExperimentPlan:
        control = control_variation(hypothesis)
        event_key = hypothesis.metric.get("event_key", "conversion")
        feature_payload = {
            "name": hypothesis.feature_name,
            "description": hypothesis.hypothesis,
            "type": "MULTIVARIATE",
            "default_enabled": True,
            "initial_value": str(control.get("value") or "control"),
            # Not a Flagsmith field; kept for our plan/docs only (unique key lives on MV options).
            "key": hypothesis.feature_key,
        }
        aggregation = (hypothesis.metric.get("aggregation") or "occurrence").lower()
        if aggregation not in {"occurrence", "count", "sum", "mean"}:
            aggregation = "occurrence"
        metric_payload = {
            "name": hypothesis.metric.get("name", "primary_conversion"),
            "aggregation": aggregation,
            "direction": metric_direction(hypothesis),
            "definition": {"version": 1, "event": event_key},
        }
        experiment_payload = {
            "name": f"{hypothesis.feature_name} experiment",
            "hypothesis": hypothesis.hypothesis,
            "metrics": [
                {
                    "metric": "<metric_id>",
                    "expected_direction": hypothesis.metric.get(
                        "expected_direction", "increase"
                    ),
                }
            ],
            "experiment_rollout": {
                "enabled": True,
                "rollout_percentage": hypothesis.rollout_percentage,
            },
        }
        sdk_checklist = [
            "Point SDK at FLAGSMITH_API_URL (self-hosted /api/v1/)",
            "Use environment key from project settings",
            "Track conversion event key matching metric definition.event",
            "Ensure warehouse_type=postgres with config.source=flagsmith_database",
            "Start the experiment (POST .../experiments/{id}/start/) before ingesting events",
            "Do not use reserved variant key 'control' on mv-options; that is initial_value",
        ]
        return ExperimentPlan(
            feature_payload=feature_payload,
            metric_payload=metric_payload,
            experiment_payload=experiment_payload,
            sdk_checklist=sdk_checklist,
        )

    def ensure_warehouse(
        self,
        hypothesis: HypothesisInput,
        *,
        approve_token: str | None = None,
    ) -> DryRunResult | dict[str, Any]:
        url = self._api(
            f"/environments/{hypothesis.environment_api_key}/warehouse-connections/"
        )
        payload = {
            "warehouse_type": "postgres",
            "name": "Flagsmith database",
            "config": {"source": "flagsmith_database"},
        }

        def execute() -> dict[str, Any]:
            status, body = self._request("GET", url)
            existing: list[dict[str, Any]] = []
            if status == 200:
                if isinstance(body, list):
                    existing = [row for row in body if isinstance(row, dict)]
                elif isinstance(body, dict):
                    maybe = body.get("results")
                    if isinstance(maybe, list):
                        existing = [row for row in maybe if isinstance(row, dict)]
            for conn in existing:
                if _is_event_store(conn):
                    return {"existing": True, "event_store": True, "connection": conn}
            for conn in existing:
                cid = conn.get("id")
                if cid is None:
                    continue
                detail = f"{url.rstrip('/')}/{int(cid)}/"
                pst, pbody = self._request("PATCH", detail, payload)
                if pst in {200, 201} and isinstance(pbody, dict) and _is_event_store(pbody):
                    return {
                        "existing": True,
                        "repaired": True,
                        "event_store": True,
                        "connection": pbody,
                    }
                # Type "flagsmith" rejects config; drop it so we can POST a usable store.
                self._request("DELETE", detail)
            status, body = self._request("POST", url, payload)
            if status not in {200, 201}:
                raise RuntimeError(f"ensure_warehouse failed ({status}): {body}")
            if not isinstance(body, dict):
                raise RuntimeError(f"unexpected warehouse response: {body}")
            return {"existing": False, "event_store": _is_event_store(body), "connection": body}

        result = with_human_gate("ensure_warehouse", payload, execute, approve_token=approve_token)
        return result

    def create_feature(
        self,
        hypothesis: HypothesisInput,
        *,
        approve_token: str | None = None,
    ) -> DryRunResult | dict[str, Any]:
        plan = self.plan_experiment(hypothesis)
        url = self._api(f"/projects/{hypothesis.project_id}/features/")
        # Drop our private 'key' field from the live POST (Flagsmith uses name + option keys).
        payload = {k: v for k, v in plan.feature_payload.items() if k != "key"}

        def execute() -> dict[str, Any]:
            status, body = self._request("POST", url, payload)
            if status in {400, 409} and self._is_name_conflict(body):
                existing = self._get_feature_by_name(
                    hypothesis.project_id, hypothesis.feature_name
                )
                if existing is None:
                    raise RuntimeError(f"create_feature failed ({status}): {body}")
                body = existing
                status = 200
            if status not in {200, 201}:
                raise RuntimeError(f"create_feature failed ({status}): {body}")
            if not isinstance(body, dict) or "id" not in body:
                raise RuntimeError(f"unexpected feature response: {body}")
            feature_id = int(body["id"])
            opt_url = self._api(
                f"/projects/{hypothesis.project_id}/features/{feature_id}/mv-options/"
            )
            existing_opts = self._list_mv_options(opt_url)
            options: list[dict[str, Any]] = list(existing_opts)
            existing_keys = {str(o.get("key") or "") for o in existing_opts}
            for row in variant_variations(hypothesis):
                key = str(row.get("key"))
                if key in existing_keys:
                    continue
                opt_payload = {
                    "feature": feature_id,
                    "type": "unicode",
                    "string_value": str(row.get("value") or row.get("key")),
                    "default_percentage_allocation": float(row.get("weightPercent") or 50),
                    "key": key,
                }
                ost, obody = self._request("POST", opt_url, opt_payload)
                if ost not in {200, 201}:
                    raise RuntimeError(f"create_mv_option failed ({ost}): {obody}")
                if not isinstance(obody, dict):
                    raise RuntimeError(f"unexpected mv-option response: {obody}")
                options.append(obody)
            out = dict(body)
            out["multivariate_options"] = options
            out["control_value"] = payload.get("initial_value")
            out["control_key"] = CONTROL_VARIANT_KEY
            return out

        result = with_human_gate("create_feature", payload, execute, approve_token=approve_token)
        return result

    def create_metric(
        self,
        hypothesis: HypothesisInput,
        *,
        approve_token: str | None = None,
    ) -> DryRunResult | dict[str, Any]:
        plan = self.plan_experiment(hypothesis)
        url = self._api(
            f"/environments/{hypothesis.environment_api_key}/experiment-metrics/"
        )
        payload = plan.metric_payload

        def execute() -> dict[str, Any]:
            status, body = self._request("POST", url, payload)
            if status not in {200, 201}:
                raise RuntimeError(f"create_metric failed ({status}): {body}")
            if not isinstance(body, dict):
                raise RuntimeError(f"unexpected response: {body}")
            return body

        result = with_human_gate("create_metric", payload, execute, approve_token=approve_token)
        return result

    def create_experiment(
        self,
        hypothesis: HypothesisInput,
        *,
        feature_id: int,
        metric_id: int,
        approve_token: str | None = None,
        multivariate_options: Optional[List[dict[str, Any]]] = None,
        control_value: str | None = None,
    ) -> DryRunResult | dict[str, Any]:
        plan = self.plan_experiment(hypothesis)
        payload = dict(plan.experiment_payload)
        payload["feature"] = feature_id
        payload["metrics"] = [
            {
                "metric": metric_id,
                "expected_direction": hypothesis.metric.get(
                    "expected_direction", "increase"
                ),
            }
        ]
        control = control_variation(hypothesis)
        ctrl_val = control_value if control_value is not None else str(control.get("value") or "control")
        options = multivariate_options or []
        mv_values = []
        for opt in options:
            opt_id = opt.get("id")
            if opt_id is None:
                continue
            weight = opt.get("default_percentage_allocation")
            if weight is None:
                # fall back to hypothesis weight for this key
                key = str(opt.get("key") or "")
                for row in variant_variations(hypothesis):
                    if str(row.get("key")) == key:
                        weight = row.get("weightPercent", 50)
                        break
            mv_values.append(
                {
                    "multivariate_feature_option": int(opt_id),
                    "percentage_allocation": float(weight if weight is not None else 50),
                }
            )
        payload["experiment_rollout"] = {
            "enabled": True,
            "rollout_percentage": hypothesis.rollout_percentage,
            "feature_state_value": {"type": "string", "value": ctrl_val},
            "multivariate_feature_state_values": mv_values,
        }
        url = self._api(f"/environments/{hypothesis.environment_api_key}/experiments/")

        def execute() -> dict[str, Any]:
            status, body = self._request("POST", url, payload)
            if status in {200, 201}:
                if not isinstance(body, dict):
                    raise RuntimeError(f"unexpected response: {body}")
                out = dict(body)
                out["existing"] = False
                return out
            blob = str(body).lower()
            if status == 409 or "already exists" in blob:
                existing = self._get_experiment_for_feature(
                    hypothesis.environment_api_key, feature_id
                )
                if existing is not None:
                    found = dict(existing)
                    found["existing"] = True
                    return found
            raise RuntimeError(f"create_experiment failed ({status}): {body}")

        result = with_human_gate(
            "create_experiment", payload, execute, approve_token=approve_token
        )
        return result


    def _get_experiment_for_feature(
        self, environment_api_key: str, feature_id: int
    ) -> dict[str, Any] | None:
        status, body = self._request(
            "GET", self._api(f"/environments/{environment_api_key}/experiments/")
        )
        if status != 200:
            return None
        rows: list = []
        if isinstance(body, list):
            rows = body
        elif isinstance(body, dict):
            maybe = body.get("results")
            if isinstance(maybe, list):
                rows = maybe
        matches = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            feat = row.get("feature")
            fid = feat.get("id") if isinstance(feat, dict) else feat
            if fid is not None and int(fid) == int(feature_id):
                matches.append(row)
        if not matches:
            return None
        running = [r for r in matches if str(r.get("status") or "").lower() == "running"]
        return running[0] if running else matches[0]

    def start_experiment(
        self,
        environment_api_key: str,
        experiment_id: int,
        *,
        approve_token: str | None = None,
    ) -> DryRunResult | dict[str, Any]:
        url = self._api(
            f"/environments/{environment_api_key}/experiments/{int(experiment_id)}/start/"
        )
        payload = {"experiment_id": int(experiment_id)}

        def execute() -> dict[str, Any]:
            status, body = self._request("POST", url, {})
            if status in {200, 201, 202}:
                if isinstance(body, dict):
                    out = dict(body)
                    out["already_started"] = False
                    return out
                return {"ok": True, "already_started": False, "raw": body}
            blob = str(body).lower()
            # Already running / completed: treat as success so the pipeline is idempotent.
            if status == 400 and (
                "unable to transition" in blob
                or "already" in blob
                or "started" in blob
            ):
                return {
                    "already_started": True,
                    "experiment_id": int(experiment_id),
                    "detail": body,
                }
            raise RuntimeError(f"start_experiment failed ({status}): {body}")

        result = with_human_gate(
            "start_experiment", payload, execute, approve_token=approve_token
        )
        return result

    def apply_proposal(
        self,
        *,
        environment_api_key: str,
        project_id: int,
        feature_name: str,
        variant_key: str,
        action: str,
        win_probability: float | None = None,
        approve_token: str | None = None,
    ) -> DryRunResult | dict[str, Any]:
        """Apply a Bayesian proposal to the live environment flag, or no-op.

        promote_winner_as_default writes the environment feature state so the
        winning variant is the default (100% allocation + feature_state_value).
        continue_experiment does not write the flag.
        """
        payload = {
            "action": action,
            "feature_name": feature_name,
            "variant_key": variant_key,
            "project_id": int(project_id),
            "win_probability": win_probability,
        }

        def execute() -> dict[str, Any]:
            return self.execute_proposal(
                environment_api_key=environment_api_key,
                project_id=int(project_id),
                feature_name=feature_name,
                variant_key=variant_key,
                action=action,
            )

        return with_human_gate(
            "apply_proposal", payload, execute, approve_token=approve_token
        )


    def execute_proposal(
        self,
        *,
        environment_api_key: str,
        project_id: int,
        feature_name: str,
        variant_key: str,
        action: str,
    ) -> dict[str, Any]:
        """Write the environment default only for promote_winner_as_default.

        continue_experiment returns applied=False
        and issue no HTTP write, even when a rollout token is present.
        """
        if action != "promote_winner_as_default":
            return {
                "applied": False,
                "action": action,
                "feature_name": feature_name,
                "reason": "proposal is not a promote; no flag write",
            }
        return self._promote_variant(
            environment_api_key=environment_api_key,
            project_id=int(project_id),
            feature_name=feature_name,
            variant_key=variant_key,
        )

    def _promote_variant(
        self,
        *,
        environment_api_key: str,
        project_id: int,
        feature_name: str,
        variant_key: str,
    ) -> dict[str, Any]:
        feature = self._get_feature_by_name(project_id, feature_name)
        if feature is None or "id" not in feature:
            raise RuntimeError(f"feature not found: {feature_name}")
        feature_id = int(feature["id"])
        options = self._list_mv_options(
            self._api(f"/projects/{project_id}/features/{feature_id}/mv-options/")
        )
        fs = self._get_environment_feature_state(environment_api_key, feature_id)
        if fs is None or fs.get("id") is None:
            raise RuntimeError("environment feature state not found")
        fs_id = int(fs["id"])
        before_value = fs.get("feature_state_value")
        before_mv = list(fs.get("multivariate_feature_state_values") or [])

        winner_value, mv_payload = _promotion_payload(
            variant_key, options, before_mv, before_value
        )
        body = {
            "enabled": True,
            "feature": feature_id,
            "feature_state_value": winner_value,
            "multivariate_feature_state_values": mv_payload,
        }
        url = self._api(f"/environments/{environment_api_key}/featurestates/{fs_id}/")
        status, resp = self._request("PATCH", url, body)
        if status not in {200, 201}:
            raise RuntimeError(f"promote_variant failed ({status}): {resp}")
        after = resp if isinstance(resp, dict) else {"raw": resp}
        return {
            "applied": True,
            "action": "promote_winner_as_default",
            "feature_id": feature_id,
            "feature_state_id": fs_id,
            "variant_key": variant_key,
            "before_value": before_value,
            "after_value": after.get("feature_state_value", winner_value),
            "after_mv": after.get("multivariate_feature_state_values") or mv_payload,
        }

    def _get_environment_feature_state(
        self, environment_api_key: str, feature_id: int
    ) -> dict[str, Any] | None:
        status, body = self._request(
            "GET", self._api(f"/environments/{environment_api_key}/featurestates/")
        )
        if status != 200:
            return None
        rows: list = []
        if isinstance(body, list):
            rows = body
        elif isinstance(body, dict):
            maybe = body.get("results")
            if isinstance(maybe, list):
                rows = maybe
        for row in rows:
            if not isinstance(row, dict):
                continue
            feat = row.get("feature")
            fid = feat.get("id") if isinstance(feat, dict) else feat
            if fid is not None and int(fid) == int(feature_id):
                return row
        return None

    def _is_name_conflict(self, body: object) -> bool:

        blob = str(body).lower()
        return "already exists" in blob or "unique" in blob

    def _get_feature_by_name(self, project_id: int, name: str) -> dict[str, Any] | None:
        status, body = self._request("GET", self._api(f"/projects/{project_id}/features/"))
        if status != 200:
            return None
        rows: list = []
        if isinstance(body, list):
            rows = body
        elif isinstance(body, dict):
            maybe = body.get("results")
            if isinstance(maybe, list):
                rows = maybe
        want = name.strip().lower()
        for row in rows:
            if isinstance(row, dict) and str(row.get("name") or "").strip().lower() == want:
                return row
        return None

    def _list_mv_options(self, url: str) -> list[dict[str, Any]]:
        status, body = self._request("GET", url)
        if status != 200:
            return []
        if isinstance(body, list):
            return [r for r in body if isinstance(r, dict)]
        if isinstance(body, dict):
            rows = body.get("results")
            if isinstance(rows, list):
                return [r for r in rows if isinstance(r, dict)]
        return []



def _is_event_store(connection: dict[str, Any]) -> bool:
    """True when POST /api/v1/events will accept SDK events for this connection."""
    config = connection.get("config")
    return isinstance(config, dict) and config.get("source") == "flagsmith_database"


def _promotion_payload(
    variant_key: str,
    options: list[dict[str, Any]],
    existing_mv: list[dict[str, Any]],
    current_value: object,
) -> tuple[object, list[dict[str, Any]]]:
    """Build feature_state_value + mv allocations that make variant_key the default."""
    option_by_id = {int(o["id"]): o for o in options if o.get("id") is not None}
    option_by_key = {str(o.get("key") or ""): o for o in options if o.get("id") is not None}
    winner_value: object = current_value
    if variant_key != "control":
        opt = option_by_key.get(variant_key)
        if opt is None:
            raise RuntimeError(f"variant option not found: {variant_key}")
        winner_value = opt.get("string_value")
        if winner_value is None:
            winner_value = opt.get("integer_value")
        if winner_value is None:
            winner_value = opt.get("boolean_value")
        winner_opt_id = int(opt["id"])
    else:
        winner_opt_id = None

    out: list[dict[str, Any]] = []
    seen_options: set[int] = set()
    for row in existing_mv:
        if not isinstance(row, dict):
            continue
        opt_id = row.get("multivariate_feature_option")
        if isinstance(opt_id, dict):
            opt_id = opt_id.get("id")
        if opt_id is None:
            continue
        opt_id = int(opt_id)
        seen_options.add(opt_id)
        alloc = 100.0 if winner_opt_id is not None and opt_id == winner_opt_id else 0.0
        item: dict[str, Any] = {
            "multivariate_feature_option": opt_id,
            "percentage_allocation": alloc,
        }
        if row.get("id") is not None:
            item["id"] = int(row["id"])
        out.append(item)
    # If the winner option has no existing FS value row, add it.
    if winner_opt_id is not None and winner_opt_id not in seen_options:
        out.append(
            {
                "multivariate_feature_option": winner_opt_id,
                "percentage_allocation": 100.0,
            }
        )
    return winner_value, out
