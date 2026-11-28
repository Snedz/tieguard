#!/usr/bin/env python3
"""Drive labelled SYNTHETIC visitors through the signup app (not real users).

Each visitor loads /api/variant (Flagsmith assigns the version), then submits the form with a
probability that depends on the version it was shown. The true rates are inputs you declare
up front; the experiment's job is to find out whether the difference is real.
"""
from __future__ import annotations

import argparse
import json
import random
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor


def _get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=30) as r:
        return json.loads(r.read())


def _post(url: str, body: dict) -> None:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    urllib.request.urlopen(req, timeout=30).read()


def run(app: str, n: int, rate_control: float, rate_variant: float, seed: int, prefix: str, run_id: str, threads: int = 12) -> dict:
    rates = {"control": rate_control, "variant_b": rate_variant}

    def visitor(i: int) -> tuple[str, bool]:
        rng = random.Random(f"{seed}-{i}")
        uid = f"{prefix}{run_id}-{i:05d}"
        info = _get(f"{app}/api/variant?uid={urllib.parse.quote(uid)}")
        convert = rng.random() < rates[info["variant"]]
        if convert:
            _post(f"{app}/api/signup", {"uid": uid})
        return info["variant"], convert

    t0 = time.time()
    with ThreadPoolExecutor(max_workers=threads) as ex:
        res = list(ex.map(visitor, range(n)))
    out: dict = {"visitors": n, "seed": seed, "declared_true_rates": rates, "traffic_label": "synthetic_test_traffic", "not_real_users": True, "seconds": round(time.time() - t0, 1)}
    for arm in rates:
        arm_res = [c for v, c in res if v == arm]
        out[arm] = {"assigned_by_flagsmith": len(arm_res), "converted_in_simulation": sum(arm_res)}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--app", default="http://127.0.0.1:8770")
    ap.add_argument("--n", type=int, default=1500)
    ap.add_argument("--rate-control", type=float, default=0.10)
    ap.add_argument("--rate-variant", type=float, default=0.16)
    ap.add_argument("--seed", type=int, default=1128)
    ap.add_argument("--prefix", default="synth-")
    ap.add_argument("--run-id", default=str(int(time.time())))
    a = ap.parse_args()
    print(json.dumps(run(a.app, a.n, a.rate_control, a.rate_variant, a.seed, a.prefix, a.run_id), indent=2))
