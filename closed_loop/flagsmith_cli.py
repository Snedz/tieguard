"""Run every Flagsmith Admin API call through the official Flagsmith CLI (v2+): `flagsmith api <path>`.

Same (status, json) contract as the stdlib HTTP transport, so the whole loop works unchanged:

    FLAGSMITH_TRANSPORT=cli FLAGSMITH_CLI_API_KEY=<Master API key> python3 scripts/live_run.py --scenario promote

`flagsmith` must be on PATH (https://docs.flagsmith.com/integrating-with-flagsmith/CLI). The CLI takes a
*Master API key* (not a user token); for a self-hosted instance it reads it from
FLAGSMITH_API_KEY_<host>_<port>, which this module sets for the subprocess only. Nothing is printed.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from typing import Any, Optional
from urllib.parse import urlparse


def host_env_name(base_url: str) -> str:
    """FLAGSMITH_API_KEY_<host>: '-' doubles, '.' and ':' become '_' (per the CLI README)."""
    u = urlparse(base_url)
    host = u.netloc or u.path
    return "FLAGSMITH_API_KEY_" + host.replace("-", "--").replace(".", "_").replace(":", "_")


def parse_cli_output(stdout: str, stderr: str, returncode: int) -> tuple[int, Any]:
    status = 200 if returncode == 0 else 0
    body_text = stdout
    m = re.match(r"HTTP/\S+ (\d{3})", stdout)
    if m:
        status = int(m.group(1))
        head, _, body_text = stdout.partition("\r\n\r\n") if "\r\n\r\n" in stdout else stdout.partition("\n\n")
    elif returncode != 0:
        e = re.search(r"returned (\d{3})", stderr)
        status = int(e.group(1)) if e else 0
    try:
        body: Any = json.loads(body_text) if body_text.strip() else {}
    except json.JSONDecodeError:
        body = {"raw": body_text[:300]}
    return status, body


def make_cli_http_request(base_url: str, api_key: str, *, binary: Optional[str] = None, timeout: int = 60):
    """Return a callable (method, url, headers, body) -> (status, json) backed by `flagsmith api`."""
    exe = binary or os.environ.get("FLAGSMITH_CLI_BIN", "flagsmith")
    base = base_url.rstrip("/")

    def request(method: str, url: str, headers: dict, body: Optional[dict]) -> tuple[int, Any]:
        if not url.startswith(base):
            raise ValueError("URL is not under the configured Flagsmith base URL")
        path = url[len(base):].lstrip("/")
        cmd = [exe, "api", "-i", "--no-input", "--api-url", base, path, "-X", method.upper()]
        data = None
        if body is not None and method.upper() != "GET":
            cmd += ["--input", "-"]
            data = json.dumps(body)
        env = dict(os.environ)
        env[host_env_name(base)] = api_key
        env.pop("FLAGSMITH_API_KEY", None)
        proc = subprocess.run(cmd, input=data, capture_output=True, text=True, env=env, timeout=timeout, check=False)
        return parse_cli_output(proc.stdout, proc.stderr, proc.returncode)

    return request
