#!/usr/bin/env python3
"""One complete, gated experiment on a self-hosted Flagsmith, end to end, with a decision record.

    python3 scripts/live_run.py --scenario promote   # real lift   -> guard passes -> human approves -> promote
    python3 scripts/live_run.py --scenario tie       # A/A test    -> tie          -> writes nothing
    python3 scripts/live_run.py --scenario srm       # lossy bug   -> SRM error    -> promote vetoed, writes nothing

Steps (each mutating call is gated by a human approve token; without one it is a dry run):
  1 pre-register hypothesis + metric + stable id      2 create flag, metric, experiment, start  [create token]
  3 start the signup app; Flagsmith assigns visitors  4 synthetic visitors (labelled, not users)
  5 official results refresh + read                   6 guard checks + Bayesian proposal (dry run)
  7 human approves: rollout token                     8 apply or refuse, then read the flag back

Writes a redacted JSON record (and prints a short summary). Tokens are never printed.
Config comes from the environment or --env-file (FLAGSMITH_API_URL, FLAGSMITH_API_TOKEN,
FLAGSMITH_ENV_KEY, FLAGSMITH_PROJECT_ID, FLAGSMITH_CREATE_APPROVE_TOKEN, FLAGSMITH_ROLLOUT_APPROVE_TOKEN).
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from closed_loop.agent import ClosedLoopExperimentAgent  # noqa: E402
from closed_loop.management_client import HypothesisInput  # noqa: E402
from apply_approved_rollout import _load_env_file, _read_flag, _redact  # noqa: E402
from simulate_visitors import run as simulate  # noqa: E402

SCENARIOS = {
    "promote": dict(
        feature="Signup form",
        key="signup_form",
        hypothesis="A 3-field signup form gets more people to submit than the 6-field form",
        rate_control=0.10, rate_variant=0.16, bug={}, run_id="p",
    ),
    "tie": dict(
        feature="Signup form AA rehearsal",
        key="signup_form_aa",
        hypothesis="A/A rehearsal: the signup submit rate is the same in both versions (nothing to ship)",
        rate_control=0.12, rate_variant=0.12, bug={}, run_id="t",
    ),
    "srm": dict(
        feature="Signup form SRM rehearsal",
        key="signup_form_srm",
        hypothesis="Rehearsal: a client bug silently drops half of the 3-field version's signup submit exposure events",
        rate_control=0.10, rate_variant=0.16, bug={"variant_b": 0.5}, run_id="s", n=3200,
    ),
}


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def render_report(rec: dict) -> str:
    """Plain-English result of one run (results you can explain)."""
    pre = rec["pre_registration"]
    official = next(s for s in rec["steps"] if s["step"].startswith("official results"))
    detail = official["proposal"]["detail"]
    rows = [("control", detail["control"]), ("variant_b", detail["leader"])]
    meta = official.get("results_meta") or {}
    final = rec["steps"][-1]
    dec = rec["decision"]
    guard = official.get("doctor") or []
    names = {"control": pre["versions"]["control"], "variant_b": pre["versions"]["variant_b"]}
    lines = [
        f"# TieGuard run: {rec['scenario']}",
        "",
        f"**Hypothesis (pre-registered before any traffic):** {pre['hypothesis']}.  ",
        f"**Metric:** `{pre['metric_event']}` (fires on form submit). **Planned split:** {pre['planned_split']}. **Visitors:** {pre['planned_visitors']} labelled synthetic visitors (not real users).  ",
        f"**Transport:** {rec.get('transport', 'stdlib HTTP')}. **Started:** {rec['started']}.",
        "",
        "| Version | Visitors (Flagsmith assigned) | Signups | Rate |",
        "|---|---|---|---|",
    ]
    for key, r in rows:
        rate = 100.0 * r["conversions"] / max(1, r["exposures"])
        lines.append(f"| {names[key]} | {r['exposures']} | {r['conversions']} | {rate:.1f}% |")
    p_ours = official["proposal"]["win_probability"]
    ctw = (meta.get("flagsmith_chance_to_win") or {}).get("variant_b")
    lines += [
        "",
        f"- **TieGuard's own Bayesian P(3-field beats 6-field): {p_ours:.4f}** (uniform prior, seeded Monte Carlo; bar to promote: {pre['win_threshold']}).",
        f"- Flagsmith's own `chance_to_win` for the same data: {ctw:.4f}." if isinstance(ctw, (int, float)) else "- Flagsmith's own chance_to_win: not reported.",
        f"- Flagsmith's own `srm_p_value`: {meta.get('flagsmith_srm_p_value')} (TieGuard computes sample-ratio mismatch itself).",
        f"- Results freshness: as_of {meta.get('as_of')}, refresh requested {meta.get('refresh_requested_at')}, fresh={meta.get('fresh')}.",
        "",
        "**Guard checks:** " + ("; ".join(f"`{g['code']}` ({g['severity']})" for g in guard) if guard else "none raised"),
    ]
    for g in guard:
        if g["code"] == "sample_ratio_mismatch":
            ev = g["evidence"]
            lines.append(f"  - sample_ratio_mismatch: observed {ev['observed_exposures']} vs planned 50/50, chi-square {ev['chi_square']} (veto at {ev['cutoff']}, p < {ev.get('p_value_threshold', 0.001)}).")
    lines += [
        "",
        f"**Decision:** `{dec['action']}`. Flag written: **{dec['flag_written']}**. Environment default `{rec['read_back']['default_before']}` -> `{rec['read_back']['default_after']}`.",
        "",
    ]
    if dec["action"] == "promote_winner_as_default" and dec["flag_written"]:
        lines.append("Why: the 3-field form cleared the pre-registered bar, the split was healthy, and a human supplied the rollout token. TieGuard changed the default and read it back.")
    elif dec["guard_errors"]:
        lines.append("Why: a guard check raised an ERROR, so the promote was vetoed even though the lift looks good and a rollout token was supplied. Nothing was written.")
    else:
        lines.append("Why: the evidence did not clear the pre-registered bar, so the experiment keeps running. Nothing was written, even with the rollout token supplied.")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--scenario", choices=sorted(SCENARIOS), required=True)
    ap.add_argument("--n", type=int, default=0, help="synthetic visitors (default: 1500, srm rehearsal 3200)")
    ap.add_argument("--seed", type=int, default=1128)
    ap.add_argument("--suffix", default="", help="append to the flag name/key (use a fresh flag per run; results of a reused flag can be stale)")
    ap.add_argument("--env-file", default="")
    ap.add_argument("--output", default="")
    ap.add_argument("--no-approve", action="store_true", help="do not supply the rollout token (shows the dry run only)")
    a = ap.parse_args()
    for cand in ([Path(a.env_file)] if a.env_file else [ROOT / ".env", Path.home() / ".config/toggle-wars/live.env"]):
        _load_env_file(cand)
    for k in ("FLAGSMITH_API_URL", "FLAGSMITH_API_TOKEN", "FLAGSMITH_ENV_KEY", "FLAGSMITH_PROJECT_ID"):
        if not os.environ.get(k):
            print(f"missing {k}", file=sys.stderr)
            return 2
    sc = SCENARIOS[a.scenario]
    a.n = a.n or sc.get("n", 1500)
    if a.suffix:
        sc = {**sc, "feature": f'{sc["feature"]} {a.suffix}', "key": f'{sc["key"]}_{a.suffix.lower().replace(" ", "_")}'}
    base = os.environ["FLAGSMITH_API_URL"].rstrip("/")
    env_key = os.environ["FLAGSMITH_ENV_KEY"]
    project_id = int(os.environ["FLAGSMITH_PROJECT_ID"])
    create_tok = os.environ.get("FLAGSMITH_CREATE_APPROVE_TOKEN") or None
    rollout_tok = None if a.no_approve else (os.environ.get("FLAGSMITH_ROLLOUT_APPROVE_TOKEN") or None)
    started = time.strftime("%Y-%m-%d %H:%M:%S %Z")
    hyp = HypothesisInput(
        project_id=project_id,
        environment_api_key=env_key,
        feature_name=sc["feature"],
        feature_key=sc["key"],
        hypothesis=sc["hypothesis"],
        variations=[
            {"key": "control", "value": "six_field", "weightPercent": 50},
            {"key": "variant_b", "value": "three_field", "weightPercent": 50},
        ],
        metric={"name": "signup_submit", "event_key": "signup_submit", "expected_direction": "increase"},
        rollout_percentage=100,
        identifier_prefix="synth-",
    )
    record: dict = {
        "scenario": a.scenario,
        "started": started,
        "transport": "flagsmith CLI v2 (flagsmith api ...)" if os.environ.get("FLAGSMITH_TRANSPORT", "").lower() == "cli" else "stdlib HTTP",
        "pre_registration": {
            "hypothesis": hyp.hypothesis,
            "metric_event": "signup_submit",
            "stable_identifier_prefix": "synth-",
            "versions": {"control": "six_field (6 fields)", "variant_b": "three_field (3 fields)"},
            "planned_split": "50/50 (Flagsmith multivariate allocation)",
            "planned_visitors": a.n,
            "min_exposures_per_arm": 500,
            "win_threshold": 0.95,
            "declared_true_rates": {"control": sc["rate_control"], "variant_b": sc["rate_variant"]},
            "seed": a.seed,
        },
        "steps": [],
    }
    agent = ClosedLoopExperimentAgent(base_url=base, min_exposures=500, win_threshold=0.95)

    # 1-2: gated create. First show the dry run (no token), then the real create (create token).
    dry = agent.author_experiment(hyp, create_approve_token=None)
    record["steps"].append({"step": "author (dry run, no token)", "all_steps_dry_run": all(s.get("dry_run") for s in dry["steps"]), "step_names": [s["step"] for s in dry["steps"]]})
    authored = agent.author_experiment(hyp, create_approve_token=create_tok)
    exp_id = authored.get("experiment_id")
    record["steps"].append({"step": "author (create token supplied by the operator)", "experiment_id": exp_id, "steps": [{"step": s["step"], "dry_run": s.get("dry_run")} for s in authored["steps"]]})
    if not exp_id:
        record["error"] = "experiment was not created"
        print(json.dumps(_redact(record), indent=2))
        return 1

    # 3-4: app + visitors
    port = _free_port()
    env = dict(os.environ)
    env.update({
        "APP_FEATURE": sc["feature"], "APP_METRIC_EVENT": "signup_submit",
        "APP_BUG_DROP_EXPOSURE": json.dumps(sc["bug"]),
    })
    srv = subprocess.Popen([sys.executable, str(ROOT / "app/server.py"), "--port", str(port)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    app = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(app + "/health", timeout=1).read()
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.2)
        sim = simulate(app, a.n, sc["rate_control"], sc["rate_variant"], a.seed, "synth-", sc["run_id"] + str(int(time.time()) % 100000))
        stats = json.loads(urllib.request.urlopen(app + "/api/stats", timeout=5).read())
        record["steps"].append({"step": "synthetic visitors (labelled, not real users)", "simulation": sim, "app_counters": stats})
    finally:
        srv.terminate()

    # 5-6: official results -> guard + proposal (dry run: no rollout token)
    preview = agent.close_loop(
        env_key, feature_key=sc["key"], feature_name=sc["feature"], experiment_id=exp_id, project_id=project_id,
        rollout_approve_token=None, hypothesis_text=hyp.hypothesis, metric_name="signup_submit",
        metric_event="signup_submit", stable_identifier="synth-", expected_weights={"control": 50.0, "variant_b": 50.0},
    )
    record["steps"].append({"step": "official results + guard checks + proposal (dry run)", **{k: preview.get(k) for k in ("stats_count", "proposal", "rollout", "preregister_gate", "doctor", "results_meta")}})

    # 7-8: the human approves with the rollout token (or --no-approve), then read back
    before = _read_flag(base, env_key, sc["feature"])
    final = agent.close_loop(
        env_key, feature_key=sc["key"], feature_name=sc["feature"], experiment_id=exp_id, project_id=project_id,
        rollout_approve_token=rollout_tok, hypothesis_text=hyp.hypothesis, metric_name="signup_submit",
        metric_event="signup_submit", stable_identifier="synth-", expected_weights={"control": 50.0, "variant_b": 50.0},
    )
    after = _read_flag(base, env_key, sc["feature"])
    record["steps"].append({"step": "human approval (rollout token) -> apply or refuse", "rollout_token_supplied": bool(rollout_tok), **{k: final.get(k) for k in ("proposal", "rollout", "doctor")}})
    record["read_back"] = {"default_before": before.get("feature_state_value"), "default_after": after.get("feature_state_value"), "changed": before.get("feature_state_value") != after.get("feature_state_value")}
    prop = (final.get("proposal") or {})
    record["decision"] = {
        "action": prop.get("recommended_action"),
        "win_probability": (prop.get("detail") or {}).get("win_probability", prop.get("win_probability")),
        "guard_errors": [d["code"] for d in (final.get("doctor") or []) if d.get("severity") == "error"],
        "flag_written": record["read_back"]["changed"],
    }
    record["finished"] = time.strftime("%Y-%m-%d %H:%M:%S %Z")
    red = _redact(record)
    text = json.dumps(red, indent=2)
    if a.output:
        Path(a.output).parent.mkdir(parents=True, exist_ok=True)
        Path(a.output).write_text(text + "\n")
        Path(a.output).with_suffix(".md").write_text(render_report(red))
    print(json.dumps({"scenario": a.scenario, "experiment_id": exp_id, "decision": red["decision"], "read_back": red["read_back"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
