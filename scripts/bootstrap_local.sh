#!/usr/bin/env bash
# One-command local bootstrap for the TieGuard demo against self-hosted Flagsmith.
# Does not print tokens. Does not overwrite a .env if one already exists.
# Usage:
#   ./scripts/bootstrap_local.sh                 # start pinned 2.291.0
#   ./scripts/bootstrap_local.sh --stop          # compose down; keeps pg volume and .env
#   ./scripts/bootstrap_local.sh --reset-volumes # compose down -v; keeps .env; DESTROYS experiment data
# Pinned images: docker.flagsmith.com/flagsmith/flagsmith:2.291.0 and postgres:15.5-alpine
# Compose file: infra/docker-compose.host-network.yml (Docker Compose v2: docker compose)
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INFRA="$ROOT/infra"
COMPOSE="$INFRA/docker-compose.host-network.yml"

ok() { printf 'ok    %s\n' "$1"; }
warn() { printf 'warn  %s\n' "$1"; }
fail() { printf 'fail  %s\n' "$1"; exit 1; }

MODE="start"
for arg in "$@"; do
  case "$arg" in
    --stop) MODE="stop" ;;
    --reset-volumes) MODE="reset-volumes" ;;
    -h|--help)
      cat <<'EOF'
Usage: ./scripts/bootstrap_local.sh [--stop | --reset-volumes]

Start, stop, or reset the pinned local Flagsmith stack.
Does not print tokens. Does not overwrite or delete .env.

  (default)          docker compose up -d on infra/docker-compose.host-network.yml
                     Images: flagsmith:2.291.0, postgres:15.5-alpine
  --stop             docker compose down (keeps the Postgres volume and .env)
  --reset-volumes    docker compose down -v (deletes experiment/event data; keeps .env)
  -h, --help         show this help
EOF
      exit 0
      ;;
    *)
      fail "unknown argument: $arg (try --help)"
      ;;
  esac
done

echo "TieGuard local bootstrap"
echo "Root: $ROOT"

if ! command -v python3 >/dev/null; then
  fail "python3 is required"
fi
ok "python3 $(python3 -c 'import sys; print(sys.version.split()[0])')"

if ! command -v docker >/dev/null; then
  fail "docker CLI is required for the live stack (or set FLAGSMITH_FORCE_MOCK=1 and skip this script)"
fi
DOCKER=(docker)
if ! docker info >/dev/null 2>&1; then
  if command -v sudo >/dev/null && sudo -n docker info >/dev/null 2>&1; then
    DOCKER=(sudo -n docker)
    ok "docker via sudo -n"
  else
    fail "docker daemon is not reachable"
  fi
else
  ok "docker daemon"
fi

if [[ ! -f "$COMPOSE" ]]; then
  fail "missing $COMPOSE"
fi

if [[ "$MODE" == "stop" || "$MODE" == "reset-volumes" ]]; then
  if [[ "$MODE" == "reset-volumes" ]]; then
    echo "Resetting stack: docker compose down -v on $COMPOSE"
    echo "This deletes the Postgres volume (experiments and events). .env is kept."
    "${DOCKER[@]}" compose -f "$COMPOSE" down -v
    ok "stack stopped and volumes removed"
  else
    echo "Stopping stack: docker compose down on $COMPOSE (volume and .env kept)"
    "${DOCKER[@]}" compose -f "$COMPOSE" down
    ok "stack stopped"
  fi
  echo "Restart with: $0"
  exit 0
fi

echo "Starting pinned Flagsmith 2.291.0 (host-network compose: API :8000, processor :8001)..."
echo "Images: docker.flagsmith.com/flagsmith/flagsmith:2.291.0, postgres:15.5-alpine"
echo "Compose: $COMPOSE (Docker Compose v2)"
"${DOCKER[@]}" compose -f "$COMPOSE" up -d

echo -n "Waiting for http://127.0.0.1:8000/health "
for i in $(seq 1 60); do
  code=$(curl -s -o /tmp/tw-health.json -w '%{http_code}' -H 'Accept: application/json' http://127.0.0.1:8000/health || true)
  if [[ "$code" == "200" ]]; then
    echo
    ok "Flagsmith API healthy on :8000"
    break
  fi
  echo -n "."
  sleep 2
  if [[ "$i" -eq 60 ]]; then
    echo
    fail "Flagsmith API did not become healthy in 120s (last HTTP ${code:-none})"
  fi
done

proc_code=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8001/ || true)
if [[ "$proc_code" =~ ^(200|301|302|404)$ ]]; then
  ok "task processor listening on :8001"
else
  warn "task processor on :8001 did not answer; experiments may not refresh until it does"
fi

ENV_FILE="$ROOT/.env"
EXAMPLE="$ROOT/.env.example"
if [[ ! -f "$ENV_FILE" ]]; then
  if [[ -f "$EXAMPLE" ]]; then
    cp "$EXAMPLE" "$ENV_FILE"
    chmod 600 "$ENV_FILE"
    warn "wrote .env from .env.example (mode 600). Fill FLAGSMITH_API_TOKEN, FLAGSMITH_ENV_KEY, and the two approve tokens. Do not commit this file."
  else
    warn "no .env or .env.example found; create a gitignored .env with API URL, token, env key, and approve tokens"
  fi
else
  ok ".env already present (not displayed)"
fi

echo
echo "Preflight (no secrets printed):"
TW_ROOT="$ROOT" python3 -c '
import os
from pathlib import Path
root = Path(os.environ["TW_ROOT"])
env = root / ".env"
print("  .env exists:", env.is_file())
if env.is_file():
    for line in env.read_text().splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip("\"").strip("'"'"'"))
needed = (
    "FLAGSMITH_API_URL",
    "FLAGSMITH_API_TOKEN",
    "FLAGSMITH_ENV_KEY",
    "FLAGSMITH_CREATE_APPROVE_TOKEN",
    "FLAGSMITH_ROLLOUT_APPROVE_TOKEN",
)
for k in needed:
    raw = os.environ.get(k, "")
    placeholder = (not raw) or ("your_" in raw.lower()) or raw.endswith("_here")
    print(f"  {k}: {'set' if raw and not placeholder else \"missing or still a placeholder\"}")
print("  next:")
print("    python3 -m unittest discover -s tests -p '"'"'test_*.py'"'"'")
print("    FLAGSMITH_FORCE_MOCK=1 python3 scripts/closed_loop_agent.py --mock-results")
print("    python3 scripts/serve_checkout_demo.py")
'

echo
echo "Bootstrap finished."
echo "  UI/API:     http://127.0.0.1:8000"
echo "  Processor:  http://127.0.0.1:8001"
echo "  Mock path:  FLAGSMITH_FORCE_MOCK=1 python3 scripts/closed_loop_agent.py --mock-results"
echo "  Checkout:   python3 scripts/serve_checkout_demo.py   # env key stays on the server"
echo "  Stop:       $0 --stop          # keeps pg volume and .env"
echo "  Reset:      $0 --reset-volumes # deletes pg volume; keeps .env"
