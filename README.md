# TieGuard

**An agent that closes a Flagsmith experiment, and knows when not to.**
Flagsmith Experimentation tells you which version is ahead. The step after that is still by hand: copy the numbers, decide, change the default. TieGuard does that step behind two human approve tokens, and it refuses to ship a tie, a broken split, or an experiment nobody pre-registered.

Built for WeMakeDevs x Flagsmith **Toggle Wars**. Entered in **Track 01 (Test Something Real)** and **Track 02 (AI Agents and Feature Flags)**.

- Demo (captioned, narrated, no face): `https://youtu.be/GDbXuFLhywM`  ·  local copy `artifacts/tieguard-demo.mp4` (captions: `artifacts/tieguard-demo.srt`)
- Repo: `https://github.com/Snedz/tieguard`
- Free and open source, MIT. Runs on self-hosted Flagsmith OSS 2.291.0 ($0).

**Judge's 5-minute path (no Docker, no tokens):**
```bash
python3 -m unittest discover -s tests -p 'test_*.py'   # 77 tests, including calibration of the promote bar
python3 scripts/replay_evidence.py                     # re-checks the three recorded live decisions
cat EVIDENCE/live-2026-11-28/srm.md                    # the veto, in plain English
```

---

## Track 01: the experiment (Test Something Real)

**Hypothesis (written before any traffic):** a 3-field signup form gets more people to submit than the 6-field form.

| | |
|---|---|
| Versions | `six_field` (name, email, password, company, role, size), `three_field` (email, password, company). A Flagsmith multivariate flag, 50/50. |
| Where it runs | `app/server.py`, a small real signup page. It asks **Flagsmith** which form to show (SDK identities endpoint), sends `$flag_exposure`, and sends the metric event when the form is submitted. Screens: `artifacts/shots/`. |
| Metric | `signup_submit`, a Flagsmith Experimentation metric, fired on form submit. |
| Pre-registration | hypothesis + metric event + stable id prefix (`synth-`) + planned split + minimum exposures per arm (500) + the bar to promote (Bayesian P(win) at least 0.95). `closed_loop/guard_checks.py` refuses to run without them. |
| Traffic | **Synthetic, and labelled as such.** 1,500 scripted visitors per run (3,200 for the SRM run), identifiers `synth-...`, every event carries `metadata.source = synthetic_test_traffic`. The FAQ allows scripted traffic. These are not users and are not traction. |
| Results read from | Flagsmith's own Experimentation results (`/experiments/{id}/results/refresh/`, then GET), checked for freshness. Not from our own counters. |

### What happened (three scripted runs on synthetic traffic, self-hosted Flagsmith, final code)

| Run | 6-field: signups/visitors | 3-field: signups/visitors | TieGuard P(3-field wins) | Flagsmith chance_to_win | Split check (chi-square vs 50/50) | Decision | Flag written |
|---|---|---|---|---|---|---|---|
| 1. Promote (true rates 10% vs 16%) | 66/754 (8.8%) | 98/746 (13.1%) | 0.997 | 0.987 | ok | `promote_winner_as_default` | yes, `six_field` -> `three_field` |
| 2. A/A tie (12% vs 12%) | 88/757 (11.6%) | 66/743 (8.9%) | 0.039 | 0.023 | ok | `continue_experiment` | no, stays `six_field` |
| 3. Lift + lossy client bug (10% vs 16%) | 152/1628 (9.3%) | 104/794 (13.1%) | 0.997 | 0.992 | 287 (veto) | `do_not_promote` | no, stays `six_field` |

![The two versions of the real signup page](artifacts/shots/app-control-6-fields.png)
![Flagsmith Experimentation results for run 1](artifacts/shots/ui-experiment-results.png)


Each run has a redacted machine record and a plain-English report in [`EVIDENCE/live-2026-11-28/`](EVIDENCE/live-2026-11-28/) (`promote.json`/`.md`, `tie.json`/`.md`, `srm.json`/`.md`). Each record's `transport` field says `flagsmith CLI v2 (flagsmith api ...)`: the official Flagsmith CLI carried the Admin API calls. `python3 scripts/prereg_refusal.py` shows the pre-registration gate refusing a sloppy plan (output in `EVIDENCE/prereg_refusal.txt`). `EVIDENCE/mcp_session.json` is a recorded session of the official MCP Python client against `scripts/mcp_server.py`.

**Run history, disclosed.** We ran these three scenarios several times while building. Those passes found real defects that we fixed (a results snapshot reused from an older flag, a 0.85 promote bar that let about 15% of true ties through, an SRM threshold at p < 0.05 that vetoed a healthy A/A run, and a guard check that ran after the write instead of before). The table is the last pass on the final code, run on fresh flags; earlier passes are not shown.

**What the results mean.** The first run is a synthetic scenario with a lift built in (true rates 10% vs 16%, declared before the run): the 3-field form wins and the default is changed after a human supplies the rollout token. The second run is an A/A test (both versions convert at the true rate of 12%; the 3-field arm happened to land lower by chance): there is nothing to ship, and TieGuard writes nothing even though the token is set. The third run has a lift that *looks* real (P(win) above the bar) but a client bug dropped half of the new version's exposure events, so the observed split is far from the planned 50/50. The comparison cannot be trusted, and TieGuard vetoes the promote. Flagsmith's own `chance_to_win` for that run is 0.992, so the results page alone would suggest a clear winner; the split check is what says not to trust it.

---

## Track 02: how it uses Flagsmith, and what it saves

| Judges look for | Where |
|---|---|
| Flagsmith CLI, API or MCP | **Management API** client (`closed_loop/management_client.py`), **Experimentation results** (`closed_loop/flagsmith_results.py`), **SDK identities + events**, **official Flagsmith CLI v2** as an alternate transport (`FLAGSMITH_TRANSPORT=cli`, `closed_loop/flagsmith_cli.py`; the evidence runs used it), and a read-only **MCP server** (`scripts/mcp_server.py`). |
| A human approves changes | Two separate tokens: create and rollout. Without a token every call is a dry run. The MCP tools never read a token and never write. |
| Clear output | One JSON record per run plus a plain-English `.md` report. |
| Saves real time | It removes three manual hops (copy results, decide, change the default) and applies guard checks that are easy to skip by hand. **We do not claim it is faster** than a careful person, and we did not time it. |

| Step | Who | Flagsmith surface |
|---|---|---|
| Pre-register hypothesis, metric, id prefix | Agent | none (local gate) |
| Create flag, metric, experiment; start | **Human** (create token) | Management API / CLI |
| Assign visitors, record exposure + metric | Signup app | SDK identities + `/api/v1/events` |
| Refresh and read official results | Agent | Experimentation results |
| Guard checks + Bayesian proposal | Agent | MCP `propose_rollout`, `diagnose_experiment` |
| Change the environment default, then read it back | **Human** (rollout token) | feature state PATCH, `GET /api/v1/flags/` |

### Closing an experiment by hand, versus with TieGuard

We did not time either, so this counts steps, not seconds.

| By hand | With TieGuard |
|---|---|
| 1. Open the experiment, refresh and read the results | agent does it (checks the snapshot is fresh) |
| 2. Check the split matches the plan (chi-square by hand or by eye) | agent does it, vetoes on mismatch |
| 3. Check sample size and that the metric matches the hypothesis | agent does it |
| 4. Decide whether the lift clears a bar you set before the test | agent does it against the pre-registered bar |
| 5. Open the flag, change the environment default | **human** supplies the rollout token; agent writes |
| 6. Re-read the flag to confirm it changed | agent reads it back |

### How it differs from a "promote the winner" agent

The obvious closeout agent picks the leader and ships it. TieGuard's design goal is the opposite default: it refuses unless the experiment was pre-registered, the results are fresh, the split is healthy and the lift clears the bar, and then it still needs a human token. The refusals are the product: tie, sample-ratio mismatch, stale results, missing pre-registration.

### The guard checks (the veto)

| Check | Severity | What it catches |
|---|---|---|
| `sample_ratio_mismatch` | **error** | Observed split vs the planned split, chi-square. Vetoes at p < 0.001 (chi-square above 10.828 for two arms). Strict on purpose: at p < 0.05 a healthy 50/50 test would be vetoed 1 time in 20. |
| `underpowered_sample_size` | warn | Fewer exposures per arm than the pre-registered minimum. |
| `peeking_early_stopping` | warn | Results read before the planned sample. |
| `metric_goal_mismatch` | warn (error for money goal vs vanity metric) | Metric words that do not match the hypothesis (for example a revenue goal measured by pageviews). |

A guard **error** turns `promote_winner_as_default` into `do_not_promote`, **before** any write. The promote bar is Bayesian P(win) of at least 0.95 with seeded Monte Carlo. Anything below it is `continue_experiment`, and writes nothing.

### Honest limits

- Traffic is synthetic. The numbers show the mechanism, not a business result.
- Some true ties still cross a 0.95 bar. In `tests/test_calibration.py` (300 simulated A/A tests, 700 visitors per arm, true rate 12%, uniform prior) 19 of 300 (6.3%) did; the test allows at most 11%. The human token is the second line of defence, not decoration.
- Flagsmith's results payload reported `srm_p_value: null` in these runs, so TieGuard computes the sample-ratio check itself. Flagsmith's own `chance_to_win` is in the table beside ours; the two are close but not identical, because TieGuard uses a uniform-prior Beta-Binomial and Flagsmith uses its own model.
- Single look at the data. If you peek repeatedly, the 0.95 bar is not a sequential test.

---

## Quick start

```bash
# 1. Tests, no Docker, no tokens
python3 -m unittest discover -s tests -p 'test_*.py'

# 2. See the decision logic on mock results (no Docker, a few seconds)
./scripts/judge_quickstart.sh

# 3. Replay the three recorded live runs offline and assert the same decisions
python3 scripts/replay_evidence.py

# 4. Use it from your coding agent (read-only MCP, stdlib only)
claude mcp add tieguard -- python3 "$PWD/scripts/mcp_server.py"
#    then: "Use propose_rollout on control 60/745 vs variant_b 107/755"
#    The same call on a 1563 vs 821 split comes back do_not_promote (sample_ratio_mismatch).
```

### Reproduce the live runs ($0, self-hosted Flagsmith)

```bash
./scripts/bootstrap_local.sh                 # pinned flagsmith:2.291.0 + postgres:15.5-alpine; never prints tokens
cp .env.example .env                          # fill in the org API token, environment key, project id, two approve tokens
python3 scripts/live_run.py --scenario promote --suffix mytry1
python3 scripts/live_run.py --scenario tie     --suffix mytry1
python3 scripts/live_run.py --scenario srm     --suffix mytry1
# use a fresh --suffix per run: results of a reused flag can be stale (TieGuard refuses stale results)
# route the Admin API calls through the official Flagsmith CLI instead of stdlib HTTP:
FLAGSMITH_TRANSPORT=cli FLAGSMITH_CLI_API_KEY=<master api key> python3 scripts/live_run.py --scenario promote --suffix mytry2
# the real signup page on its own (needs the env vars above and the feature name in APP_FEATURE):
python3 app/server.py --port 8770
# record a real MCP client session against the server:
python3 scripts/mcp_session.py EVIDENCE/live-2026-11-28/srm.json EVIDENCE/live-2026-11-28/promote.json   # pip install mcp
# re-render the demo from the evidence:
python3 scripts/render_demo.py --records EVIDENCE/live-2026-11-28 --shots artifacts/shots --mcp EVIDENCE/mcp_session.json --out artifacts/tieguard-demo.mp4
```

Variables (`.env`, gitignored; never commit real values):

| Variable | Purpose |
|---|---|
| `FLAGSMITH_API_URL` | `http://127.0.0.1:8000` |
| `FLAGSMITH_API_TOKEN` | organisation Management API token |
| `FLAGSMITH_ENV_KEY` | environment key (SDK identities + events) |
| `FLAGSMITH_PROJECT_ID` | numeric project id |
| `FLAGSMITH_CREATE_APPROVE_TOKEN` | human gate for creating the flag, metric, experiment, and starting it |
| `FLAGSMITH_ROLLOUT_APPROVE_TOKEN` | human gate for changing the environment default |

Flagsmith 2.291.0 notes we hit and handled: self-hosted event ingest needs a `postgres` warehouse with `config.source = flagsmith_database`; metrics are created at `/experiment-metrics/`; the results endpoint can return a stale snapshot for a reused flag, so TieGuard checks `as_of` against the refresh request.

## Layout

| Path | What |
|---|---|
| `closed_loop/` | engine: Bayesian proposal, guard checks, Flagsmith clients (HTTP and CLI), the gated agent |
| `app/` | the real signup page and its tiny server |
| `scripts/` | `live_run.py` (a full run), `simulate_visitors.py`, `mcp_server.py`, `mcp_session.py`, `render_demo.py`, `judge_quickstart.sh`, `bootstrap_local.sh` |
| `templates/` | a copy-and-fill pre-registration template |
| `tests/` | unit tests, including calibration of the promote bar |
| `EVIDENCE/` | redacted run records and reports; `python3 scripts/replay_evidence.py` re-checks them offline |

## License

MIT.
