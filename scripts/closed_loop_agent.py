#!/usr/bin/env python3
"""CLI for Track 02 closed-loop experimentation agent (live stack or mock results)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from closed_loop.agent import ClosedLoopExperimentAgent, default_hypothesis

MOCK_RESULTS = [
    {"key": "control", "conversions": 30, "exposures": 3000},
    {"key": "variant_b", "conversions": 45, "exposures": 3000},
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Toggle Wars closed-loop agent")
    parser.add_argument(
        "--create-approve-token",
        default=os.environ.get("FLAGSMITH_CREATE_APPROVE_TOKEN", ""),
        help="Human gate for Management API POSTs (feature/metric/experiment)",
    )
    parser.add_argument(
        "--rollout-approve-token",
        default=os.environ.get("FLAGSMITH_ROLLOUT_APPROVE_TOKEN", ""),
        help="Human gate for flag rollout apply",
    )
    parser.add_argument(
        "--mock-results",
        action="store_true",
        help="Use mock experiment results (no live results GET)",
    )
    args = parser.parse_args()
    force_mock = args.mock_results or os.environ.get("FLAGSMITH_FORCE_MOCK", "").strip().lower() in {
        "1", "true", "yes",
    }
    # Mock mode must not inherit live approve tokens from the environment.
    if force_mock:
        create_tok = None
        rollout_tok = None
    else:
        create_tok = args.create_approve_token or None
        rollout_tok = args.rollout_approve_token or None
    agent = ClosedLoopExperimentAgent()
    out = agent.run_pipeline(
        default_hypothesis(),
        create_approve_token=create_tok,
        rollout_approve_token=rollout_tok,
        mock_results=MOCK_RESULTS if force_mock or not create_tok else None,
    )
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())