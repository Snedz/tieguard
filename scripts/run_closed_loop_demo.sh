#!/usr/bin/env bash
# Track 03 self-hosted Flagsmith when Docker is up; mock when not ($0).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
if ! command -v docker >/dev/null 2>&1; then
  export FLAGSMITH_FORCE_MOCK=1
  echo "docker not found — FLAGSMITH_FORCE_MOCK=1" >&2
fi
exec python3 "$ROOT/scripts/demo_closed_loop_rollout.py"