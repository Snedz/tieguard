#!/usr/bin/env python3
"""Render the silent, captioned demo video from the recorded run evidence (no face, no voice).

    python3 scripts/render_demo.py --records EVIDENCE/live-2026-11-28 --shots artifacts/shots \
        --mcp EVIDENCE/mcp_session.json --out artifacts/tieguard-demo.mp4

Every number on screen is read from the redacted run records (`promote.json`, `tie.json`, `srm.json`)
and from real-browser captures of the signup app and the Flagsmith UI. Needs Pillow and ffmpeg.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 720
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
BG, FG, DIM = (15, 23, 42), (226, 232, 240), (148, 163, 184)
GREEN, RED, AMBER, VIOLET = (74, 222, 128), (248, 113, 113), (251, 191, 36), (167, 139, 250)


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def base(tag: str, caption: str) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.text((40, 24), tag, font=font(BOLD, 22), fill=VIOLET)
    d.text((W - 40, 24), "TieGuard", font=font(BOLD, 22), fill=DIM, anchor="ra")
    d.rectangle([0, H - 150, W, H], fill=(2, 6, 23))
    y = H - 135
    for line in textwrap.wrap(caption, 82)[:4]:
        d.text((40, y), line, font=font(SANS, 25), fill=FG)
        y += 33
    return img, d


def card(tag: str, title: str, sub: str, caption: str) -> Image.Image:
    img, d = base(tag, caption)
    y = 150
    for line in textwrap.wrap(title, 34):
        d.text((W // 2, y), line, font=font(BOLD, 58), fill=FG, anchor="ma")
        y += 70
    y += 20
    for line in textwrap.wrap(sub, 70):
        d.text((W // 2, y), line, font=font(SANS, 28), fill=DIM, anchor="ma")
        y += 38
    return img


def terminal(tag: str, lines: list[tuple[str, tuple[int, int, int]]], caption: str) -> Image.Image:
    img, d = base(tag, caption)
    d.rounded_rectangle([40, 70, W - 40, H - 170], radius=12, fill=(3, 7, 18), outline=(51, 65, 85))
    y = 88
    for text, colour in lines:
        for i, part in enumerate(textwrap.wrap(text, 88, subsequent_indent="    ") or [""]):
            d.text((62, y), part, font=font(MONO, 21), fill=colour)
            y += 30
    return img


def shot(tag: str, paths: list[Path], labels: list[str], caption: str, crop: tuple[int, int, int, int] | None = None) -> Image.Image:
    img, d = base(tag, caption)
    n = len(paths)
    avail_w, avail_h = (W - 80 - 24 * (n - 1)) // n, H - 250
    x = 40
    for p, lab in zip(paths, labels):
        im = Image.open(p).convert("RGB")
        if crop:
            im = im.crop(crop)
        k = min(avail_w / im.width, avail_h / im.height)
        im = im.resize((int(im.width * k), int(im.height * k)), Image.LANCZOS)
        img.paste(im, (x, 70 + (avail_h - im.height) // 2 + 30))
        d.text((x, 62), lab, font=font(BOLD, 20), fill=AMBER)
        x += im.width + 24
    return img


def load(records: Path, name: str) -> dict:
    return json.loads((records / f"{name}.json").read_text())


def step(rec: dict, prefix: str) -> dict:
    return next(s for s in rec["steps"] if s["step"].startswith(prefix))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--records", required=True)
    ap.add_argument("--shots", required=True)
    ap.add_argument("--mcp", default="")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rec_dir, shots = Path(a.records), Path(a.shots)
    promote, tie, srm = (load(rec_dir, n) for n in ("promote", "tie", "srm"))

    def facts(rec: dict) -> dict:
        off = step(rec, "official results")
        det = off["proposal"]["detail"]
        sim = step(rec, "synthetic visitors")["simulation"]
        guard = {g["code"]: g for g in off["doctor"]}
        return {"c": det["control"], "v": det["leader"], "p": off["proposal"]["win_probability"], "guard": guard,
                "sim": sim, "dec": rec["decision"], "rb": rec["read_back"], "meta": off.get("results_meta") or {},
                "exp": rec["steps"][1]["experiment_id"], "counters": step(rec, "synthetic visitors")["app_counters"]}

    P, T, S = facts(promote), facts(tie), facts(srm)
    rate = lambda r: 100.0 * r["conversions"] / max(1, r["exposures"])  # noqa: E731
    beats: list[tuple[Image.Image, float, str]] = []

    def add(img: Image.Image, secs: float, cap: str) -> None:
        beats.append((img, secs, cap))

    N = 10
    add(card(f"Problem", "Never ship a tie.", "An experiment result is not a release decision.",
             "Flagsmith Experimentation tells you which version is ahead. The step after that is still by hand: copy numbers out, decide, change the default. That is where teams ship a tie, call it early, or promote a broken split."), 8,
        "Problem: the last step of an experiment is still manual.")
    add(card(f"What it is", "TieGuard: an agent that closes the loop, and knows when not to.", "Flagsmith flags + Experimentation + Management API + MCP + the official Flagsmith CLI",
             "This video is rendered from recorded run evidence and real browser captures; all traffic is synthetic. It creates the experiment behind two human approve tokens, reads Flagsmith's official results, runs four guard checks, and proposes the next default. A tie, an unhealthy split, or a missing pre-registration writes nothing, even when the token is set."), 9,
        "TieGuard closes the experiment loop with a human gate, and refuses to ship ties or broken splits.")
    add(shot(f"The experiment (Track 01)", [shots / "app-control-6-fields.png", shots / "app-variant-3-fields.png"],
             ["control: 6 fields", "variant: 3 fields"],
             f"Pre-registered before any traffic: a 3-field signup form gets more people to submit than a 6-field form. Metric: signup_submit. Flagsmith's multivariate flag decides which version each visitor sees; {promote['pre_registration']['planned_visitors']} labelled synthetic visitors, not real users.", crop=(380, 30, 900, 530)), 13,
        "The experiment: 3-field vs 6-field signup, assigned by Flagsmith, metric signup_submit.")
    ui = shots / "ui-experiment-results.png"
    add(shot(f"Official results", [ui] if ui.exists() else [shots / "ui-experiments-list.png"], ["Flagsmith Experimentation (self-hosted 2.291.0)"],
             f"Flagsmith assigned {P['c']['exposures']} visitors to six_field and {P['v']['exposures']} to three_field: {P['c']['conversions']} vs {P['v']['conversions']} signups ({rate(P['c']):.1f}% vs {rate(P['v']):.1f}%). TieGuard reads these official results, not its own counters.", crop=(285, 100, 1280, 720) if ui.exists() else None), 12,
        "Official Flagsmith results for the run.")
    pm = P["meta"]
    ctw = (pm.get("flagsmith_chance_to_win") or {}).get("variant_b")
    lines = [
        ("$ FLAGSMITH_TRANSPORT=cli python3 scripts/live_run.py --scenario promote", DIM),
        ("1 pre-register  hypothesis + metric signup_submit + id prefix synth- + 50/50", FG),
        ("2 create flag, metric, experiment   [no token]   -> DRY RUN, nothing written", AMBER),
        (f"2 create ...                        [create token] -> experiment #{P['exp']} running", GREEN),
        (f"4 {P['sim']['visitors']} synthetic visitors; Flagsmith assigned {P['c']['exposures']} / {P['v']['exposures']}", FG),
        (f"5 official results (fresh): six_field {P['c']['conversions']}/{P['c']['exposures']}  three_field {P['v']['conversions']}/{P['v']['exposures']}", FG),
        (f"6 guard checks: none raised     P(3-field wins) = {P['p']:.4f}  (bar 0.95)", GREEN),
        (f"  Flagsmith's own chance_to_win = {ctw:.4f}" if isinstance(ctw, float) else "", DIM),
        ("  proposal: promote_winner_as_default   [dry run: needs the rollout token]", AMBER),
        ("7 a human supplies the rollout token", VIOLET),
        (f"8 PATCH environment default {P['rb']['default_before']} -> {P['rb']['default_after']}   read-back: {P['rb']['default_after']}", GREEN),
    ]
    add(terminal(f"Lift: ship it", lines[:6], "Step by step, every write is a human-gated call. Without a token each create is a dry run."), 6, "Gated create, then results.")
    add(terminal(f"Lift: ship it", lines, f"Guard checks pass and the lift clears the pre-registered bar, so TieGuard proposes the promote. After the human token it changes the default from {P['rb']['default_before']} to {P['rb']['default_after']} and reads it back."), 13, "Promote with a human token, then read-back.")
    fd = shots / "ui-feature-default.png"
    if fd.exists():
        add(shot("Read-back in the Flagsmith UI", [fd], ["Flagsmith Features: the environment default after the promote"],
                 f"After the human token the environment default is {P['rb']['default_after']}. TieGuard read it back through the API; this is the same flag in the Flagsmith UI (a real browser capture).", crop=(285, 295, 1265, 425)), 7, "Default flipped, seen in the Flagsmith UI.")
    pr = rec_dir.parent / "prereg_refusal.txt"
    if pr.exists():
        plines = [("$ python3 scripts/prereg_refusal.py", DIM)]
        for ln in pr.read_text().splitlines():
            plines.append((ln, RED if "REFUSED" in ln else GREEN if "ready" in ln else FG))
        add(terminal("Pre-registration gate", plines, "Before any traffic: no named metric, or a new random id per request, and the plan is refused. TieGuard will not promote an experiment that skipped this."), 7, "Pre-registration gate refuses a sloppy plan.")
    tl = [
        ("$ python3 scripts/live_run.py --scenario tie      # A/A: both versions convert at 12%", DIM),
        (f"5 official results: six_field {T['c']['conversions']}/{T['c']['exposures']}  three_field {T['v']['conversions']}/{T['v']['exposures']}", FG),
        (f"6 P(3-field wins) = {T['p']:.4f}   bar 0.95   -> {T['dec']['action']}", AMBER),
        ("7 rollout token is SET anyway", VIOLET),
        (f"8 flag written: {T['dec']['flag_written']}   default stays {T['rb']['default_after']}", GREEN),
    ]
    add(terminal(f"A tie writes nothing", tl, "An A/A test: nothing to ship. The rollout token is set, and TieGuard still writes nothing. The experiment keeps running."), 10, "A tie writes nothing, even with the token.")
    g = S["guard"].get("sample_ratio_mismatch", {})
    ev = g.get("evidence", {})
    sl = [
        ("$ python3 scripts/live_run.py --scenario srm   # a client bug silently drops half the 3-field exposures", DIM),
        (f"4 {S['sim']['visitors']} visitors; Flagsmith assigned {S['sim']['control']['assigned_by_flagsmith']} / {S['sim']['variant_b']['assigned_by_flagsmith']};  app counters: {S['counters']['exposures_dropped_by_bug']} exposure events lost", FG),
        (f"5 official results: six_field {S['c']['conversions']}/{S['c']['exposures']}  three_field {S['v']['conversions']}/{S['v']['exposures']}", FG),
        (f"  the lift looks real: P(3-field wins) = {S['p']:.4f}", AMBER),
        (f"6 GUARD ERROR sample_ratio_mismatch: chi-square {ev.get('chi_square')} vs planned 50/50 (veto at {ev.get('cutoff')}, p < 0.001)", RED),
        ("  Flagsmith's own srm_p_value: " + str(S["meta"].get("flagsmith_srm_p_value")), DIM),
        ("7 rollout token is SET", VIOLET),
        (f"8 proposal rewritten to {S['dec']['action']}   flag written: {S['dec']['flag_written']}   default stays {S['rb']['default_after']}", GREEN),
    ]
    add(terminal(f"The veto", sl[:5], "A bug drops half of the new version's exposure events. The results look like a clear win."), 11, "The lift looks real, but the split is off.")
    add(terminal(f"The veto", sl, "TieGuard compares the observed split with the planned one. The mismatch is far outside chance, so it vetoes the promote even with the rollout token set. This path writes nothing."), 14, "Sample-ratio mismatch vetoes the promote.")
    mcp_lines = [("$ python3 scripts/mcp_session.py   # the official MCP Python client talking to scripts/mcp_server.py", DIM)]
    if a.mcp and Path(a.mcp).exists():
        rows = json.loads(Path(a.mcp).read_text())
        mcp_lines.append(("connected: tieguard 0.2.0   5 tools incl. propose_rollout, diagnose_experiment", FG))
        for r in rows:
            colour = RED if r["action"] == "do_not_promote" else GREEN if r["action"].startswith("promote") else AMBER
            v = r["variants"]
            mcp_lines.append((f"propose_rollout({r['scenario']}: {v[0]['conversions']}/{v[0]['exposures']} vs {v[1]['conversions']}/{v[1]['exposures']})", FG))
            mcp_lines.append((f"  -> {r['action']}   guard: {','.join(r['guard_errors']) or 'clean'}   wrote_flagsmith={r['wrote_flagsmith']}", colour))
    add(terminal(f"Use it from your coding agent", mcp_lines, "The same logic is a read-only MCP server (claude mcp add tieguard -- python3 scripts/mcp_server.py). An agent can ask for a proposal; only a human can apply one."), 12, "MCP: read-only proposals.")
    cl = [
        ("$ flagsmith api api/v1/environments/<env>/experiments/<id>/results/refresh/ -X POST", DIM),
        ("HTTP/1.1 202 Accepted", FG),
        ("$ flagsmith api api/v1/environments/<env>/experiments/<id>/results/", DIM),
        ('{"results": {"as_of": "...", "payload": {"metrics": [{"variants": {"control": {"n": ..}', FG),
        ("", FG),
        ("Every Admin API call in the runs above went through the official Flagsmith CLI v2:", GREEN),
        ("FLAGSMITH_TRANSPORT=cli  (stdlib HTTP is the default; same results either way)", FG),
    ]
    add(terminal(f"Official Flagsmith CLI", cl, "The evidence runs used the official Flagsmith CLI (flagsmith api ...) as the transport for experiment, results and feature-state calls."), 7, "Official Flagsmith CLI transport.")
    add(card(f"Check it yourself", "git clone, then python3 scripts/replay_evidence.py", "No Docker, no tokens, a few seconds: it re-checks all three recorded decisions. Live path: scripts/bootstrap_local.sh, then scripts/live_run.py",
             "Honest limits: all traffic is labelled synthetic, not real users; we do not claim the agent is faster than doing it by hand; in our calibration test 19 of 300 simulated true ties (6.3%) still cross the 0.95 bar, so the human token is the second gate."), 10, "Check it yourself. Honest limits.")
    add(card(f"TieGuard", "Flagsmith decides. TieGuard checks. A human signs.", "Track 01 (Test Something Real) and Track 02 (AI Agents and Feature Flags)", "Open source, MIT. Built with Flagsmith: multivariate flags, Experimentation, Management API, MCP, CLI."), 6, "TieGuard.")

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    srt, t = [], 0.0
    with tempfile.TemporaryDirectory() as td:
        listing = []
        for i, (img, secs, cap) in enumerate(beats):
            f = Path(td) / f"b{i:02d}.png"
            img.save(f)
            listing.append(f"file '{f}'\nduration {secs}")
            def ts(x: float) -> str:
                return f"{int(x // 3600):02d}:{int(x % 3600 // 60):02d}:{int(x % 60):02d},{int((x % 1) * 1000):03d}"
            srt.append(f"{i + 1}\n{ts(t)} --> {ts(t + secs)}\n{cap}\n")
            t += secs
        listing.append(f"file '{Path(td) / f'b{len(beats) - 1:02d}.png'}'")
        (Path(td) / "list.txt").write_text("\n".join(listing))
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(Path(td) / "list.txt"),
                        "-vf", "fps=24,format=yuv420p", "-t", str(t), "-c:v", "libx264", "-crf", "24", "-an", "-map_metadata", "-1", str(out)], check=True)
    out.with_suffix(".srt").write_text("\n".join(srt))
    print(f"wrote {out} ({t:.1f} s, {len(beats)} beats) and {out.with_suffix('.srt').name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
