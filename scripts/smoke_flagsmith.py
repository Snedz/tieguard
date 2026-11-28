#!/usr/bin/env python3
"""REST smoke test against self-hosted Flagsmith compose (local, $0).

Usage:
  cd infra && docker compose up -d
  export FLAGSMITH_API_TOKEN=...   # optional — skips write probes if unset
  python3 ../scripts/smoke_flagsmith.py

Does not start experiments or mutate production flags without --write (human).
"""
from __future__ import annotations

import json
import os
import random
import sys
import urllib.error
import urllib.request
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from closed_loop.bayesian import beta_binomial_win_probability

BASE = os.environ.get("FLAGSMITH_API_URL", "http://127.0.0.1:8000").rstrip("/")
API = f"{BASE}/api/v1"
TOKEN = os.environ.get("FLAGSMITH_API_TOKEN", "")


def _get(path: str) -> tuple[int, dict | list | str]:
    url = f"{API}{path}"
    headers = {"Accept": "application/json"}
    if TOKEN:
        headers["Authorization"] = f"Token {TOKEN}"
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            body = resp.read().decode()
            try:
                return resp.status, json.loads(body)
            except json.JSONDecodeError:
                return resp.status, body[:500]
    except urllib.error.HTTPError as exc:
        err = exc.read().decode(errors="replace")[:500]
        return exc.code, {"error": err}
    except urllib.error.URLError as exc:
        return 0, {"error": str(exc.reason)}


def bayesian_win_probability(
    control_conversions: int,
    control_exposures: int,
    variant_conversions: int,
    variant_exposures: int,
) -> float:
    """Delegate to closed_loop Monte Carlo (keeps smoke script API stable)."""
    return beta_binomial_win_probability(
        control_conversions,
        control_exposures,
        variant_conversions,
        variant_exposures,
        samples=2000,
        rng=random.Random(42),
    )


def main() -> int:
    print(f"==> Flagsmith smoke base={BASE}")
    status, health = _get("/health/")
    print(f"GET /api/v1/health/ -> {status}")
    if status == 0:
        print(json.dumps(health, indent=2))
        print("FAIL: is docker compose up? cd infra", file=sys.stderr)
        return 2

    if not TOKEN:
        print("SKIP: FLAGSMITH_API_TOKEN unset — health-only probe")
        print("OK: reachability")
        return 0

    status, projects = _get("/projects/")
    print(f"GET /api/v1/projects/ -> {status}")
    if status != 200:
        print(json.dumps(projects, indent=2))
        return 1

    pcount = len(projects) if isinstance(projects, list) else 0
    print(f"projects: {pcount}")

    demo = bayesian_win_probability(42, 1000, 51, 1000)
    print(f"demo win probability (variant vs control): {demo}")

    print("OK: REST smoke")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())