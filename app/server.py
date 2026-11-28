#!/usr/bin/env python3
"""A tiny signup page whose form length is decided by a Flagsmith multivariate flag.

* GET  /                 the page (examples: /?uid=visitor-1)
* GET  /api/variant?uid= asks Flagsmith (identities endpoint, server side) which version this
                         visitor gets, records the `$flag_exposure` event, returns the field list.
* POST /api/signup       records the pre-registered metric event (`signup_submit`).

Flagsmith, not this script, assigns visitors to versions. The environment key stays on the server.
Visitors whose id starts with `synth-` are labelled `synthetic_test_traffic` in event metadata.
Nothing a visitor types is stored or sent anywhere.

Config (env or flags): FLAGSMITH_API_URL, FLAGSMITH_ENV_KEY, APP_FEATURE, APP_METRIC_EVENT,
APP_VALUE_MAP (JSON: flag value -> variant key), APP_FIELDS_MAP (JSON: flag value -> field list),
APP_BUG_DROP_EXPOSURE (JSON: variant key -> fraction of exposure events silently lost; used only to
rehearse a sample-ratio-mismatch bug).
"""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HTML = Path(__file__).with_name("signup.html")
THREE = ["email", "password", "company"]
SIX = ["name", "email", "password", "company", "role", "size"]


class State:
    def __init__(self) -> None:
        self.base = os.environ.get("FLAGSMITH_API_URL", "http://127.0.0.1:8000").rstrip("/")
        self.env_key = os.environ.get("FLAGSMITH_ENV_KEY", "")
        self.feature = os.environ.get("APP_FEATURE", "Signup form")
        self.metric = os.environ.get("APP_METRIC_EVENT", "signup_submit")
        self.value_map = json.loads(os.environ.get("APP_VALUE_MAP", '{"six_field":"control","three_field":"variant_b"}'))
        self.fields_map = json.loads(os.environ.get("APP_FIELDS_MAP", json.dumps({"six_field": SIX, "three_field": THREE})))
        self.bug = json.loads(os.environ.get("APP_BUG_DROP_EXPOSURE", "{}") or "{}")
        self.rng = random.Random(1128)
        self.lock = threading.Lock()
        self.seen: dict[str, str] = {}
        self.counts = {"variant_requests": 0, "exposures_sent": 0, "exposures_dropped_by_bug": 0, "metric_sent": 0, "errors": 0}


S = State()


def _post(path: str, body: dict, headers: dict) -> tuple[int, dict]:
    req = urllib.request.Request(
        S.base + path, data=json.dumps(body).encode(), method="POST",
        headers={"Content-Type": "application/json", "Accept": "application/json", **headers},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode()
            return resp.status, json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode(errors="replace")
        try:
            return exc.code, json.loads(raw)
        except json.JSONDecodeError:
            return exc.code, {"error": raw[:200]}


def _meta(uid: str, variant: str) -> dict:
    meta = {"app": "acme-signup", "arm": variant}
    if uid.startswith("synth-"):
        meta["source"] = "synthetic_test_traffic"
    return meta


def _event(uid: str, event: dict) -> None:
    status, payload = _post("/api/v1/events", {"events": [event]}, {"X-Environment-Key": S.env_key})
    if status >= 400 or (isinstance(payload, dict) and payload.get("rejected")):
        with S.lock:
            S.counts["errors"] += 1


def variant_for(uid: str) -> dict:
    status, payload = _post("/api/v1/identities/", {"identifier": uid, "traits": []}, {"X-Environment-Key": S.env_key})
    if status != 200:
        raise RuntimeError(f"identities returned {status}")
    flag = next((f for f in payload.get("flags", []) if f["feature"]["name"] == S.feature), None)
    if flag is None:
        raise RuntimeError(f"flag {S.feature!r} not found")
    value = flag["feature_state_value"]
    variant = S.value_map.get(value, "control")
    with S.lock:
        S.seen[uid] = variant
        S.counts["variant_requests"] += 1
        drop = S.bug.get(variant, 0.0) > 0 and S.rng.random() < float(S.bug[variant])
    if drop:
        with S.lock:
            S.counts["exposures_dropped_by_bug"] += 1
    else:
        _event(uid, {
            "event": "$flag_exposure", "feature_name": S.feature, "identifier": uid,
            "value": variant, "timestamp": int(time.time() * 1000), "metadata": _meta(uid, variant),
        })
        with S.lock:
            S.counts["exposures_sent"] += 1
    return {"feature": S.feature, "value": value, "variant": variant, "fields": S.fields_map.get(value, SIX)}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: object) -> None:  # quiet
        pass

    def _json(self, code: int, obj: object) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        from urllib.parse import parse_qs, urlparse
        u = urlparse(self.path)
        if u.path in ("/", "/index.html"):
            body = HTML.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif u.path == "/api/variant":
            uid = (parse_qs(u.query).get("uid") or [""])[0]
            if not uid:
                return self._json(400, {"error": "uid required"})
            try:
                self._json(200, variant_for(uid))
            except Exception as exc:  # noqa: BLE001
                with S.lock:
                    S.counts["errors"] += 1
                self._json(502, {"error": str(exc)[:200]})
        elif u.path == "/api/stats":
            with S.lock:
                self._json(200, dict(S.counts))
        elif u.path == "/health":
            self._json(200, {"ok": True})
        else:
            self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802
        if self.path != "/api/signup":
            return self.send_error(404)
        n = int(self.headers.get("Content-Length") or 0)
        try:
            uid = json.loads(self.rfile.read(n) or b"{}").get("uid", "")
        except json.JSONDecodeError:
            uid = ""
        with S.lock:
            variant = S.seen.get(uid)
        if not uid or variant is None:
            return self._json(400, {"error": "unknown uid (load /api/variant first)"})
        _event(uid, {"event": S.metric, "identifier": uid, "timestamp": int(time.time() * 1000), "metadata": _meta(uid, variant)})
        with S.lock:
            S.counts["metric_sent"] += 1
        self._json(200, {"ok": True})


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8770)
    args = ap.parse_args()
    if not S.env_key:
        print("FLAGSMITH_ENV_KEY is not set (never print it).", file=sys.stderr)
        return 2
    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    srv.daemon_threads = True
    print(f"signup app on http://{args.host}:{args.port}/  feature={S.feature!r}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
