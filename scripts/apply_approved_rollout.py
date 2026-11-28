#!/usr/bin/env python3
"""Apply an approved Bayesian promote to the live environment flag.

Snapshots the SDK default value before and after so a visible flag change
can be verified. Does not print tokens or environment keys.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from urllib.request import Request, urlopen

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from closed_loop.agent import ClosedLoopExperimentAgent


SECRET_KEYS = (
    "FLAGSMITH_API_TOKEN",
    "FLAGSMITH_ENV_KEY",
    "FLAGSMITH_CREATE_APPROVE_TOKEN",
    "FLAGSMITH_ROLLOUT_APPROVE_TOKEN",
    "FLAGSMITH_ADMIN_PASSWORD",
)


def _load_env_file(path: Path) -> None:
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _redact(obj: object) -> object:
    secrets = [os.environ.get(k, "") for k in SECRET_KEYS]
    secrets = [s for s in secrets if s and len(s) >= 4]

    def scrub(value: object) -> object:
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                key_u = k.upper()
                sensitive = any(s in key_u for s in ("TOKEN", "PASSWORD", "SECRET", "API_KEY", "ENV_KEY"))
                # Keep booleans like rollout_approve_token_required.
                if sensitive and not k.endswith("_required") and not isinstance(v, bool):
                    out[k] = "[redacted]"
                else:
                    out[k] = scrub(v)
            return out
        if isinstance(value, list):
            return [scrub(v) for v in value]
        if isinstance(value, str):
            text = value
            for secret in secrets:
                text = text.replace(secret, "[redacted]")
            text = re.sub(r"ser\.[A-Za-z0-9_-]+", "ser.[redacted]", text)
            return text
        return value

    return scrub(obj)


def _read_flag(base_url: str, env_key: str, feature_name: str) -> dict:
    req = Request(
        base_url.rstrip("/") + "/api/v1/flags/",
        headers={"X-Environment-Key": env_key, "Accept": "application/json"},
    )
    with urlopen(req, timeout=20) as resp:
        flags = json.loads(resp.read().decode())
    rows = flags if isinstance(flags, list) else flags.get("flags") or []
    for row in rows:
        if not isinstance(row, dict):
            continue
        feat = row.get("feature") if isinstance(row.get("feature"), dict) else {}
        name = row.get("feature_name") or feat.get("name")
        if name == feature_name:
            return {
                "feature_name": name,
                "feature_id": feat.get("id") or row.get("feature_id"),
                "feature_state_id": row.get("id") or row.get("feature_state_id"),
                "enabled": row.get("enabled"),
                "feature_state_value": row.get("feature_state_value") or row.get("value"),
            }
    return {"feature_name": feature_name, "error": "flag not found"}


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply an approved promote to a live Flagsmith flag")
    parser.add_argument("--feature-name", default=os.environ.get("FLAGSMITH_FEATURE_NAME", "Checkout CTA Demo"))
    parser.add_argument("--feature-key", default="checkout_cta_demo")
    parser.add_argument("--experiment-id", type=int, default=int(os.environ.get("FLAGSMITH_EXPERIMENT_ID", "3")))
    parser.add_argument("--project-id", type=int, default=int(os.environ.get("FLAGSMITH_PROJECT_ID", "1")))
    parser.add_argument(
        "--rollout-approve-token",
        default=os.environ.get("FLAGSMITH_ROLLOUT_APPROVE_TOKEN", ""),
        help="Human gate; without it this script stays dry-run",
    )
    parser.add_argument("--env-file", default="", help="Optional dotenv to load first")
    parser.add_argument("--output", default="", help="Write redacted JSON evidence to this path")
    parser.add_argument(
        "--metric-name",
        default="checkout_click",
        help="Pre-registered metric name; required to promote",
    )
    parser.add_argument(
        "--metric-event",
        default="checkout_click",
        help="Pre-registered event key; required to promote",
    )
    parser.add_argument(
        "--stable-identifier",
        default="synth-",
        help="Declared visitor/device id prefix; required to promote",
    )
    parser.add_argument(
        "--hypothesis",
        default="Shorter CTA copy increases checkout clicks",
        help="Pre-registered hypothesis text passed to the doctor",
    )
    args = parser.parse_args()

    if args.env_file:
        _load_env_file(Path(args.env_file))
    else:
        for candidate in (
            Path.home() / ".config/toggle-wars/live.env",
            _ROOT / ".env",
        ):
            _load_env_file(candidate)

    base = os.environ.get("FLAGSMITH_API_URL", "http://127.0.0.1:8000")
    env_key = os.environ.get("FLAGSMITH_ENV_KEY", "")
    if not env_key:
        print("FLAGSMITH_ENV_KEY is required", file=sys.stderr)
        return 2

    before = _read_flag(base, env_key, args.feature_name)
    agent = ClosedLoopExperimentAgent(win_threshold=0.95, min_exposures=500)
    close = agent.close_loop(
        env_key,
        feature_key=args.feature_key,
        feature_name=args.feature_name,
        experiment_id=args.experiment_id,
        project_id=args.project_id,
        rollout_approve_token=args.rollout_approve_token or None,
        hypothesis_text=args.hypothesis,
        metric_name=args.metric_name,
        metric_event=args.metric_event,
        stable_identifier=args.stable_identifier,
    )
    after = _read_flag(base, env_key, args.feature_name)
    changed = before.get("feature_state_value") != after.get("feature_state_value")
    evidence = {
        "traffic_label": "synthetic_test_traffic",
        "not_real_users": True,
        "feature_name": args.feature_name,
        "experiment_id": args.experiment_id,
        "base_url": base,
        "flag_before": before,
        "close_loop": close,
        "flag_after": after,
        "visible_flag_change": changed,
    }
    text = json.dumps(_redact(evidence), indent=2)
    print(text)
    if args.output:
        out = Path(args.output)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n")
    applied = False
    rollout = close.get("rollout") or {}
    if not rollout.get("dry_run"):
        result = rollout.get("result") or {}
        applied = bool(result.get("applied"))
    # Success if we either applied a promote and the default changed,
    # or stayed dry-run / continue (non-zero only on apply-without-change).
    if applied and not changed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
