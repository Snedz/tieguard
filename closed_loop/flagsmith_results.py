"""Read experiment variation stats from Flagsmith REST (mockable)."""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable, List, Optional


@dataclass(frozen=True)
class VariationStats:
    key: str
    conversions: int
    exposures: int


HttpGet = Callable[[str, dict], tuple[int, object]]
HttpRequest = Callable[[str, str, dict, dict | None], tuple[int, object]]


def _default_http_get(url: str, headers: dict) -> tuple[int, object]:
    return _default_http_request("GET", url, headers, None)


def _default_http_request(
    method: str, url: str, headers: dict, body: dict | None
) -> tuple[int, object]:
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers = {**headers, "Content-Type": "application/json"}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read().decode()
            try:
                return resp.status, json.loads(raw) if raw else {}
            except json.JSONDecodeError:
                return resp.status, raw[:500]
    except urllib.error.HTTPError as exc:
        err = exc.read().decode(errors="replace")[:800]
        try:
            return exc.code, json.loads(err)
        except json.JSONDecodeError:
            return exc.code, {"error": err}
    except urllib.error.URLError as exc:
        return 0, {"error": str(exc.reason)}


def _variant_dict_to_rows(variants: dict) -> list[dict]:
    rows: list[dict] = []
    for key, stats in variants.items():
        if not isinstance(stats, dict):
            continue
        rows.append(
            {
                "key": str(key),
                "exposures": int(
                    stats.get("n")
                    or stats.get("exposures")
                    or stats.get("evaluations")
                    or stats.get("samples")
                    or 0
                ),
                "conversions": int(
                    stats.get("sum")
                    or stats.get("conversions")
                    or stats.get("total_conversions")
                    or 0
                ),
            }
        )
    return rows


def _rows_from_payload(payload: object) -> list:
    if isinstance(payload, list):
        return payload
    if not isinstance(payload, dict):
        raise ValueError("expected a list of variation result objects, or a results wrapper")

    # Official 2.291.0 experiment results: {results: {payload: {metrics: [{variants: {control: {n, sum}}}]}}}
    results = payload.get("results")
    if isinstance(results, dict):
        inner = results.get("payload") if isinstance(results.get("payload"), dict) else results
        if isinstance(inner, dict) and isinstance(inner.get("metrics"), list) and inner["metrics"]:
            variants = inner["metrics"][0].get("variants")
            if isinstance(variants, dict):
                return _variant_dict_to_rows(variants)
            if isinstance(variants, list):
                return variants
        # sometimes results is already a list of variants
        maybe_list = results.get("variants") if isinstance(results.get("variants"), list) else None
        if maybe_list:
            return maybe_list

    # Bare official payload (no wrapper)
    if isinstance(payload.get("metrics"), list) and payload["metrics"]:
        variants = payload["metrics"][0].get("variants")
        if isinstance(variants, dict):
            return _variant_dict_to_rows(variants)
        if isinstance(variants, list):
            return variants

    for key in ("variants", "results", "data"):
        val = payload.get(key)
        if isinstance(val, list):
            return val
        if isinstance(val, dict) and val and all(isinstance(v, dict) for v in val.values()):
            return _variant_dict_to_rows(val)
    raise ValueError("expected a list of variation result objects, or a results wrapper")


def parse_variation_results(payload: object) -> List[VariationStats]:
    """Normalize Flagsmith-style result blobs into variation stats.

    Accepts a bare list, the trait-based 2.291.0 wrapper
    {"feature": "...", "variants": [{"variant", "evaluations", "conversions", ...}]},
    or the experimentation results document
    {"results": {"payload": {"metrics": [{"variants": {"control": {"n", "sum"}}}]}}}.
    """
    rows = _rows_from_payload(payload)
    out: List[VariationStats] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(
            row.get("variant")
            or row.get("multivariate_option_value")
            or row.get("key")
            or row.get("name")
            or ""
        )
        conversions = int(row.get("conversions") or row.get("total_conversions") or row.get("sum") or 0)
        exposures = int(
            row.get("evaluations")
            or row.get("exposures")
            or row.get("total_exposures")
            or row.get("samples")
            or row.get("n")
            or 0
        )
        if not key:
            continue
        out.append(VariationStats(key=key, conversions=conversions, exposures=exposures))
    if len(out) < 2:
        raise ValueError("need at least control + one variant in results")
    return out


class FlagsmithResultsClient:
    """GET experiment results; inject http_get / http_request for tests."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8000",
        api_token: str = "",
        *,
        http_get: Optional[HttpGet] = None,
        http_request: Optional[HttpRequest] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_token = api_token
        self.last_meta: dict = {}
        self._http_request = http_request or _default_http_request
        if http_get is not None:
            self._http_get = http_get
        elif http_request is not None:
            self._http_get = lambda url, headers: http_request("GET", url, headers, None)
        else:
            self._http_get = _default_http_get

    def _headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self.api_token:
            headers["Authorization"] = f"Token {self.api_token}"
        return headers

    def refresh_experiment_results(
        self, environment_api_key: str, experiment_id: int
    ) -> tuple[int, object]:
        url = (
            f"{self.base_url}/api/v1/environments/{environment_api_key}"
            f"/experiments/{int(experiment_id)}/results/refresh/"
        )
        return self._http_request("POST", url, self._headers(), {})

    def get_experiment_results(
        self,
        environment_api_key: str,
        *,
        feature_id: Optional[int] = None,
        feature_name: Optional[str] = None,
        experiment_id: Optional[int] = None,
        results_path: Optional[str] = None,
        refresh: bool = True,
        refresh_wait_s: float = 2.0,
        refresh_attempts: int = 15,
    ) -> List[VariationStats]:
        if experiment_id is not None and results_path is None:
            return self._get_official_experiment_results(
                environment_api_key,
                int(experiment_id),
                refresh=refresh,
                refresh_wait_s=refresh_wait_s,
                refresh_attempts=refresh_attempts,
            )

        path = results_path or (
            f"/api/v1/environments/{environment_api_key}/experiments/results/"
        )
        url = f"{self.base_url}{path}"
        # Official query param on the trait-based endpoint is the feature *name*.
        feature = feature_name if feature_name is not None else feature_id
        if feature is not None:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}{urllib.parse.urlencode({'feature': feature})}"

        status, body = self._http_get(url, self._headers())
        if status != 200:
            raise RuntimeError(f"Flagsmith results GET failed ({status}): {body}")
        return parse_variation_results(body)

    def _get_official_experiment_results(
        self,
        environment_api_key: str,
        experiment_id: int,
        *,
        refresh: bool,
        refresh_wait_s: float,
        refresh_attempts: int,
    ) -> List[VariationStats]:
        url = (
            f"{self.base_url}/api/v1/environments/{environment_api_key}"
            f"/experiments/{experiment_id}/results/"
        )
        if refresh:
            rst, rbody = self.refresh_experiment_results(environment_api_key, experiment_id)
            # 202 accepted, 429 recently requested — either way, poll GET.
            if rst not in {200, 202, 429} and rst != 400:
                # 400 "before the experiment starts" should surface clearly.
                raise RuntimeError(
                    f"Flagsmith results refresh failed ({rst}): {rbody}"
                )

        last_error = "official experiment results were empty"
        attempts = max(1, refresh_attempts if refresh else 1)
        # A GET can return the PREVIOUS snapshot while the refresh we just asked for is still being
        # computed. Only accept a payload whose as_of is not older than the refresh request.
        require_fresh = bool(refresh) and rst in {200, 202}
        for attempt in range(attempts):
            status, body = self._http_get(url, self._headers())
            if status != 200:
                last_error = f"Flagsmith experiment results GET failed ({status}): {body}"
            else:
                meta = _results_meta(body)
                if require_fresh and meta.get("fresh") is False:
                    last_error = (
                        "Flagsmith results are older than the refresh request "
                        f"(as_of {meta.get('as_of')} < requested {meta.get('refresh_requested_at')})"
                    )
                else:
                    try:
                        stats = parse_variation_results(body)
                    except ValueError as exc:
                        last_error = str(exc)
                    else:
                        meta["refresh_http_status"] = rst if refresh else None
                        self.last_meta = meta
                        return stats
            if attempt < attempts - 1:
                time.sleep(refresh_wait_s)
        raise RuntimeError(last_error)


def _results_meta(body: object) -> dict:
    """Freshness and Flagsmith's own numbers from an official results payload (best effort)."""
    meta: dict = {}
    res = body.get("results") if isinstance(body, dict) else None
    if not isinstance(res, dict):
        return meta
    as_of, requested = res.get("as_of"), res.get("refresh_requested_at")
    meta["as_of"], meta["refresh_requested_at"] = as_of, requested
    if as_of and requested:
        meta["fresh"] = str(as_of) >= str(requested)  # ISO-8601 UTC strings compare in time order
    payload = res.get("payload") if isinstance(res.get("payload"), dict) else {}
    meta["flagsmith_srm_p_value"] = payload.get("srm_p_value")
    for m in payload.get("metrics") or []:
        inf = (m or {}).get("inference") or {}
        meta["flagsmith_chance_to_win"] = {k: v.get("chance_to_win") for k, v in inf.items() if isinstance(v, dict)}
        break
    return meta
