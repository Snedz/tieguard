#!/usr/bin/env bash
# Judge quickstart: full agent pipeline on mock results.
# No Docker, no live Flagsmith, no create/rollout tokens. Typically well under 5s.
# This is a thin wrapper around the existing mock command, not a second pipeline:
#   FLAGSMITH_FORCE_MOCK=1 python3 scripts/closed_loop_agent.py --mock-results
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
unset FLAGSMITH_CREATE_APPROVE_TOKEN FLAGSMITH_ROLLOUT_APPROVE_TOKEN FLAGSMITH_API_TOKEN || true
export FLAGSMITH_FORCE_MOCK=1
exec python3 scripts/closed_loop_agent.py --mock-results "$@"
