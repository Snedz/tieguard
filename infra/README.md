# Flagsmith local (OSS, $0)

**Purpose:** Local Management API + Experimentation trial warehouse for Toggle Wars prep and hack window. **Not production.**

## Prerequisites

- Docker Engine + Docker Compose v2 (**verified** [Flagsmith Docker guide](https://docs.flagsmith.com/deployment/docker))
- Ports **8000** (API/UI) and **8001** (task processor) free on the host

## Run

```bash
cd infra
docker compose up
```

1. Open http://localhost:8000 — **verified:** first visit shows “Welcome to Flagsmith”; create admin via UI (superuser).
2. Create an organisation and project; copy **Organisation API token** (Management API) and **Environment key** (SDK) from project settings.
3. For experimentation trials, use **Environment Settings → Warehouse → Flagsmith database** so SDK events land in Postgres (**verified** [Docker architecture — Experimentation](https://docs.flagsmith.com/deployment/docker)).

## SDK base URL (self-hosted)

Point client SDKs at:

`http://localhost:8000/api/v1/`

(**verified** [Docker — override API endpoint](https://docs.flagsmith.com/deployment/docker))

## Secrets

- Change `DJANGO_SECRET_KEY` and `WAREHOUSE_CREDENTIALS_SECRET` before any non-local use.
- Never commit API tokens; use env files ignored by git.

## Bridge blocked? Host-network overlay (round 3)

Some VMs allow Docker but block **container-to-container** TCP on the default bridge (`migrate-db` → `postgres:5432` times out while postgres is healthy).

```bash
cd infra
docker compose -f docker-compose.host-network.yml up -d
# API still at http://127.0.0.1:8000
# Task processor binds :8001 (GUNICORN_CMD_ARGS) so it does not clash with the API on host network.
```

Or auto-try both:

```bash
cd tieguard
chmod +x scripts/try_live_compose.sh
./scripts/try_live_compose.sh   # writes EVIDENCE/closed_loop_demo_live_<date>.log
```

Flagsmith does **not** ship a supported SQLite single-container mode for experimentation warehouse in this pin — Postgres remains required.

## Cloud agent / locked-down VM (2026-11-20)

If both bridge and host-network fail, use mock mode (`FLAGSMITH_FORCE_MOCK=1`). Use a machine with a Docker daemon for the live UI.

## No Docker on CI / cloud agent

If `docker` is unavailable:

```bash
cd tieguard
export FLAGSMITH_FORCE_MOCK=1
./scripts/run_closed_loop_demo.sh
python3 -m unittest tests/test_closed_loop_integration.py -v
```

`scripts/flagsmith_stack.py` picks **mock** when Docker is missing or health check fails. Run a real `docker compose up` before hack submission for a **live** demo take.

**Agent VM 2026-11-19:** no Docker — mock transcript saved at `../EVIDENCE/closed_loop_demo_vm_2026-11-19.log` (see `../EVIDENCE/README.md`).

## Stop / reset

```bash
docker compose down
# remove data volume if you need a clean slate:
docker compose down -v
```

**Never** run `git reset --hard` on shared checkouts when iterating locally.

## Image pin

- `docker.flagsmith.com/flagsmith/flagsmith:2.291.0` — **verified** tag list on Docker Hub 2026-11-16.