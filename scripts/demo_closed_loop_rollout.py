#!/usr/bin/env python3
"""Closed-loop flag rollout demo — mock by default, live compose when reachable.

Usage:
  python3 scripts/demo_closed_loop_rollout.py              # mock pipeline (always)
  FLAGSMITH_API_URL=http://127.0.0.1:8000 python3 ...     # live health + results if up

Prints JSON: health, proposal, dry_run rollout payload (human approve token still required).
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Callable, Tuple

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from closed_loop.flagsmith_results import FlagsmithResultsClient, parse_variation_results
from closed_loop.loop import ClosedLoopEngine

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
from flagsmith_stack import (
    compose_hint,
    detect_stack_mode,
    force_mock_requested,
    health_reachable,
    live_stack_blocker_note,
    probe_live_api,
)

BASE = os.environ.get("FLAGSMITH_API_URL", "http://127.0.0.1:8000").rstrip("/")
MOCK_RESULTS = [
    {"key": "control", "conversions": 30, "exposures": 3000},
    {"key": "variant_b", "conversions": 45, "exposures": 3000},
]


def _urllib_get(url: str, headers: dict) -> Tuple[int, Any]:
    import urllib.error
    import urllib.request

    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            body = resp.read().decode()
            try:
                return resp.status, json.loads(body)
            except json.JSONDecodeError:
                return resp.status, body[:500]
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode(errors="replace") or "{}")
    except urllib.error.URLError:
        return 0, {"error": "unreachable"}


def mock_http_get(url: str, headers: dict) -> Tuple[int, Any]:
    if url.endswith("/api/v1/health/"):
        return 200, {"ok": True}
    if "experiments/results" in url:
        return 200, MOCK_RESULTS
    return 404, {"error": "not found"}


def pick_http_get() -> Tuple[str, Callable[..., Tuple[int, Any]]]:
    if force_mock_requested():
        return "mock", mock_http_get
    if health_reachable(BASE):
        return "live", _urllib_get
    if detect_stack_mode(BASE) == "mock":
        return "mock", mock_http_get
    return "mock", mock_http_get


def main() -> int:
    mode, http_get = pick_http_get()
    client = FlagsmithResultsClient(base_url=BASE, http_get=http_get)
    engine = ClosedLoopEngine(client, win_threshold=0.95, min_exposures_per_arm=500)
    health_status, health_body = http_get(f"{BASE}/api/v1/health/", {"Accept": "application/json"})
    live_probe = probe_live_api(BASE) if mode == "live" else (False, None)
    results_source = "management_api"
    results_note = None
    try:
        stats = client.get_experiment_results(os.environ.get("FLAGSMITH_ENV_KEY", "env-demo"))
    except RuntimeError as exc:
        if mode != "live":
            raise
        results_source = "mock_fallback_pending_org_token"
        results_note = str(exc)
        stats = parse_variation_results(MOCK_RESULTS)
    proposal = engine.propose_next_variant(stats, control_key="control")
    dry = engine.apply_flag_change(proposal, feature_key="demo_cta")
    blocker = live_stack_blocker_note() if mode == "mock" else None
    out = {
        "mode": mode,
        "base_url": BASE,
        "health_status": health_status,
        "health": health_body,
        "live_api_probe": live_probe[1] if live_probe[0] else None,
        "results_source": results_source,
        "results_note": results_note,
        "stack_blocker": blocker,
        "proposal": proposal.to_json_dict(),
        "rollout": {
            "dry_run": dry.dry_run,
            "payload": dry.payload,
            "approve_token_required": True,
        },
    }
    print(json.dumps(out, indent=2))
    if mode == "mock":
        print(
            f"note: using mock closed-loop ({compose_hint()} for live Track 03 OSS)",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())