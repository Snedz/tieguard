# Toggle Wars — pinned dependencies (pre-window only)

**Purpose:** Fixed list for T0 install and judge README. **T0 (hack open):** **Wed Nov 25, 2026, 9:30 PM ET** — rule 04 head start approved 2026-11-24.

| Dependency | Pin | Source | $0 |
| --- | --- | --- | :---: |
| **Python** | 3.10+ (VM: 3.12) | `T0_RUNBOOK.md` | ✓ |
| **Docker Engine** | 24+ | Host install | ✓ |
| **Docker Compose** | v2 plugin (`docker compose`) | `T0_RUNBOOK.md` | ✓ |
| **Flagsmith OSS** | `docker.flagsmith.com/flagsmith/flagsmith:2.291.0` | `infra/docker-compose.yml` | ✓ |
| **Postgres** | `postgres:15.5-alpine` | `infra/docker-compose.yml` | ✓ |
| **ffmpeg** | distro package (optional) | Demo mux only | ✓ |
| **Git** | 2.30+ | Submission repo | ✓ |

**Flagsmith OSS docs (verified 2026-11-24):**

- Docker guide: https://docs.flagsmith.com/deployment/docker — `localhost:8000`, Postgres, separate `migrate` before `flagsmith` service (our compose matches).
- Upstream reference file: https://raw.githubusercontent.com/Flagsmith/flagsmith/main/docker-compose.yml

**Not pinned in prep (hack window):** Node client SDK build, Flagsmith Cloud tier, paid warehouses.

**CI without Docker:** `export FLAGSMITH_FORCE_MOCK=1` — unit tests stay green (`tests/`).