"""Detect self-hosted Flagsmith vs mock fallback for demos and smoke tests."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import urllib.error
import urllib.request
from typing import Literal

StackMode = Literal["live", "mock"]


def docker_cli_available() -> bool:
    return shutil.which("docker") is not None


def docker_daemon_reachable() -> bool:
    """True when `docker info` succeeds (CLI present is not enough on some CI VMs).

    Tries unsudo'd `docker info`, then `sudo -n docker info` (group membership
    may be missing in the current shell even when the daemon is up).
    """
    if not docker_cli_available():
        return False
    for cmd in (["docker", "info"], ["sudo", "-n", "docker", "info"]):
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=8,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            continue
        if proc.returncode == 0:
            return True
    return False


def force_mock_requested() -> bool:
    return os.environ.get("FLAGSMITH_FORCE_MOCK", "").strip().lower() in {
        "1",
        "true",
        "yes",
    }


def probe_live_api(base_url: str, timeout: float = 3.0) -> tuple[bool, str | None]:
    """True when a Management API route responds (JSON ok, or 401/403 auth wall — not SPA HTML)."""
    base = base_url.rstrip("/")
    for path in ("/health", "/api/v1/health/", "/api/v1/organisations/"):
        url = f"{base}{path}"
        req = urllib.request.Request(url, headers={"Accept": "application/json"}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode(errors="replace")
                if body.lstrip().startswith("<"):
                    continue
                if 200 <= resp.status < 300:
                    try:
                        data = json.loads(body)
                        if isinstance(data, dict) and (
                            data.get("ok") is True
                            or data.get("DatabaseBackend") == "working"
                        ):
                            return True, "health_json"
                    except json.JSONDecodeError:
                        return True, f"http_{resp.status}"
                return True, f"http_{resp.status}"
        except urllib.error.HTTPError as exc:
            body = exc.read().decode(errors="replace")
            if body.lstrip().startswith("<"):
                continue
            if exc.code in {401, 403}:
                return True, f"api_auth_{exc.code}"
        except (urllib.error.URLError, TimeoutError):
            continue
    return False, None


def health_reachable(base_url: str, timeout: float = 3.0) -> bool:
    ok, _ = probe_live_api(base_url, timeout=timeout)
    return ok


def detect_stack_mode(base_url: str | None = None) -> StackMode:
    if force_mock_requested():
        return "mock"
    if not docker_daemon_reachable():
        return "mock"
    base = (base_url or os.environ.get("FLAGSMITH_API_URL", "http://127.0.0.1:8000")).rstrip("/")
    return "live" if health_reachable(base) else "mock"


def compose_hint() -> str:
    return (
        "cd infra && docker compose up -d "
        "# if postgres:5432 times out across bridge, try: "
        "docker compose -f docker-compose.host-network.yml up -d "
        "or ./scripts/try_live_compose.sh"
    )


def live_stack_blocker_note() -> str | None:
    """Return human-readable blocker when Docker exists but OSS stack is not reachable."""
    if force_mock_requested():
        return None
    if not docker_cli_available():
        return "docker CLI not on PATH — use FLAGSMITH_FORCE_MOCK=1 or install Docker"
    if not docker_daemon_reachable():
        return (
            "docker CLI present but daemon unreachable (cloud agent / CI) — "
            "use host-network compose on a machine with a running Docker daemon, "
            "or FLAGSMITH_FORCE_MOCK=1"
        )
    base = os.environ.get("FLAGSMITH_API_URL", "http://127.0.0.1:8000").rstrip("/")
    if health_reachable(base):
        return None
    return (
        "Flagsmith Management API not detected at "
        f"{base} (no JSON health/auth response). Bridge compose: postgres healthy but "
        "migrate cannot reach postgres:5432. Try host overlay: "
        "docker compose -f docker-compose.host-network.yml up -d"
    )