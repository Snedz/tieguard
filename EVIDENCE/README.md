# Evidence index

| File | What |
|---|---|
| `live-2026-11-28/promote.json` / `.md` | Run 1: lift built into synthetic traffic, guard checks pass, human token, default changed and read back |
| `live-2026-11-28/tie.json` / `.md` | Run 2: A/A test, no winner, nothing written with the token set |
| `live-2026-11-28/srm.json` / `.md` | Run 3: lift that looks real, lossy client bug, sample-ratio mismatch, promote vetoed |
| `mcp_session.json`, `mcp_session.transcript.txt` | Official MCP Python client talking to `scripts/mcp_server.py` on the counts from those runs |

All traffic is labelled synthetic (`metadata.source = synthetic_test_traffic`, identifiers `synth-...`). Tokens, keys and environment keys are redacted. The records were produced on a self-hosted Flagsmith OSS 2.291.0 with `FLAGSMITH_TRANSPORT=cli` (official Flagsmith CLI v2).

Re-check offline: `python3 scripts/replay_evidence.py`.
