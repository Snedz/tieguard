#!/usr/bin/env python3
"""Talk to scripts/mcp_server.py with the OFFICIAL MCP Python client (pip install mcp), as a coding agent would.

    python3 scripts/mcp_session.py EVIDENCE/live-2026-11-28/srm.json EVIDENCE/live-2026-11-28/promote.json

For each decision record it takes the official per-version counts from the run, asks the server
`propose_rollout`, and prints the transcript. The server is read-only: it never writes Flagsmith.
"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
except ImportError:  # pragma: no cover
    sys.exit("pip install mcp   (the official MCP Python SDK) and rerun")

ROOT = Path(__file__).resolve().parents[1]


def variants_from_record(path: str) -> tuple[str, list[dict]]:
    rec = json.loads(Path(path).read_text())
    prop = next(s for s in rec["steps"] if s["step"].startswith("official results"))["proposal"]["detail"]
    rows = [prop["control"], prop["leader"]]
    return rec["scenario"], [{"key": r["key"], "conversions": r["conversions"], "exposures": r["exposures"]} for r in rows]


async def main(paths: list[str]) -> int:
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "scripts/mcp_server.py")])
    out: list[dict] = []
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            init = await session.initialize()
            tools = await session.list_tools()
            print(f"connected: {init.server_info.name} {init.server_info.version}; tools: " + ", ".join(t.name for t in tools.tools))
            for path in paths:
                scenario, variants = variants_from_record(path)
                args = {"variants": variants, "feature_key": "signup_form", "metric_event": "signup_submit",
                        "expected_weights": {"control": 50, "variant_b": 50}}
                res = await session.call_tool("propose_rollout", args)
                body = json.loads(res.content[0].text)
                row = {
                    "scenario": scenario, "variants": variants,
                    "action": body["rollout_dry_run"]["payload"].get("action"),
                    "win_probability": body["proposal"]["win_probability"],
                    "guard_errors": [f["code"] for f in body["doctor"] if f["severity"] == "error"],
                    "wrote_flagsmith": body["wrote_flagsmith"], "human_approval_required": body["human_approval_required"],
                }
                print(json.dumps(row))
                out.append(row)
    Path(ROOT / "EVIDENCE/mcp_session.json").write_text(json.dumps(out, indent=2) + "\n") if (ROOT / "EVIDENCE").is_dir() else None
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:] or ["EVIDENCE/live-2026-11-28/promote.json"])))
