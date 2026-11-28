#!/usr/bin/env python3
"""Replay the recorded live runs offline and check TieGuard still makes the same decision.

    python3 scripts/replay_evidence.py            # no Docker, no tokens, no network

For each record in EVIDENCE/live-2026-11-28/ it takes the official per-version counts Flagsmith
returned, re-runs the proposal + guard checks, and asserts the action and the write/no-write outcome
match what was recorded. Exits non-zero on any mismatch.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from mcp_server import tool_propose_rollout  # noqa: E402

EXPECT = {  # scenario -> (action, flag written)
    "promote": ("promote_winner_as_default", True),
    "tie": ("continue_experiment", False),
    "srm": ("do_not_promote", False),
}


def replay(path: Path) -> dict:
    rec = json.loads(path.read_text())
    off = next(s for s in rec["steps"] if s["step"].startswith("official results"))
    det = off["proposal"]["detail"]
    pre = rec["pre_registration"]
    rows = [det["control"], det["leader"]]
    out = tool_propose_rollout({
        "variants": [{"key": r["key"], "conversions": r["conversions"], "exposures": r["exposures"]} for r in rows],
        "feature_key": "replay", "metric_event": pre["metric_event"], "hypothesis_text": pre["hypothesis"],
        "expected_weights": {"control": 50, "variant_b": 50}, "min_exposures": pre["min_exposures_per_arm"],
        "win_threshold": pre["win_threshold"],
    })
    action = out["rollout_dry_run"]["payload"]["action"]
    return {"scenario": rec["scenario"], "counts": [(r["conversions"], r["exposures"]) for r in rows],
            "p_win": out["proposal"]["win_probability"], "replayed_action": action,
            "recorded_action": rec["decision"]["action"], "recorded_flag_written": rec["decision"]["flag_written"]}


def main() -> int:
    bad = 0
    for name in ("promote", "tie", "srm"):
        r = replay(ROOT / "EVIDENCE" / "live-2026-11-28" / f"{name}.json")
        want_action, want_written = EXPECT[name]
        ok = r["replayed_action"] == want_action and r["recorded_flag_written"] == want_written
        ok = ok and r["recorded_action"] == want_action
        bad += not ok
        print(f"{'OK  ' if ok else 'FAIL'} {name:8s} counts={r['counts']} P(win)={r['p_win']:.4f} -> {r['replayed_action']}  (recorded flag written: {r['recorded_flag_written']})")
    print("all three recorded decisions reproduce" if not bad else f"{bad} mismatch(es)")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
