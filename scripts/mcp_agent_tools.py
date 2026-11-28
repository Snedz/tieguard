#!/usr/bin/env python3
"""Track 02 prototype: MCP-shaped JSON tool surface for coding agents (stdlib only).

Not a network MCP server — emits tool catalog + structured results for agent harnesses.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
if str(_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(_ROOT / "scripts"))

from flagsmith_stack import compose_hint, detect_stack_mode, docker_cli_available  # noqa: E402

TOOLS: List[Dict[str, Any]] = [
    {
        "name": "toggle_wars_stack_status",
        "description": "Report self-hosted Flagsmith stack mode (live vs mock) and compose hint.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "toggle_wars_author_pipeline",
        "description": "Hypothesis → gated Flagsmith creates → Bayesian close loop (mock results when stack down).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mock_results": {"type": "boolean", "default": True},
            },
        },
    },
    {
        "name": "toggle_wars_closed_loop_demo",
        "description": "Run Bayesian closed-loop proposal + dry-run rollout JSON (mock when stack down).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "base_url": {"type": "string", "default": "http://127.0.0.1:8000"},
            },
        },
    },
]


def _run_closed_loop_demo(base_url: str) -> Dict[str, Any]:
    import demo_closed_loop_rollout as demo  # type: ignore

    demo.BASE = base_url.rstrip("/")
    mode, http_get = demo.pick_http_get()
    client = demo.FlagsmithResultsClient(base_url=demo.BASE, http_get=http_get)
    engine = demo.ClosedLoopEngine(client, win_threshold=0.95, min_exposures_per_arm=500)
    health_status, health_body = http_get(f"{demo.BASE}/api/v1/health/", {"Accept": "application/json"})
    stats = client.get_experiment_results("env-demo")
    proposal = engine.propose_next_variant(stats, control_key="control")
    dry = engine.apply_flag_change(proposal, feature_key="demo_cta")
    return {
        "mode": mode,
        "base_url": demo.BASE,
        "health_status": health_status,
        "health": health_body,
        "proposal": proposal.to_json_dict(),
        "rollout": {
            "dry_run": dry.dry_run,
            "payload": dry.payload,
            "approve_token_required": True,
        },
    }


_MOCK_RESULTS = [
    {"key": "control", "conversions": 30, "exposures": 3000},
    {"key": "variant_b", "conversions": 45, "exposures": 3000},
]


def _run_author_pipeline(mock_results: bool) -> Dict[str, Any]:
    from closed_loop.agent import ClosedLoopExperimentAgent, default_hypothesis

    agent = ClosedLoopExperimentAgent()
    out = agent.run_pipeline(
        default_hypothesis(),
        mock_results=_MOCK_RESULTS if mock_results else None,
    )
    out["stack_mode"] = detect_stack_mode()
    return out


def call_tool(name: str, arguments: Dict[str, Any] | None = None) -> Dict[str, Any]:
    arguments = arguments or {}
    if name == "toggle_wars_stack_status":
        base = arguments.get("base_url", "http://127.0.0.1:8000")
        return {
            "docker_cli": docker_cli_available(),
            "stack_mode": detect_stack_mode(base),
            "compose_hint": compose_hint(),
        }
    if name == "toggle_wars_author_pipeline":
        return _run_author_pipeline(bool(arguments.get("mock_results", True)))
    if name == "toggle_wars_closed_loop_demo":
        return _run_closed_loop_demo(arguments.get("base_url", "http://127.0.0.1:8000"))
    raise KeyError(f"unknown tool: {name}")


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Toggle Wars MCP-shaped agent tools")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list-tools", help="Print tool catalog JSON")
    call = sub.add_parser("call-tool", help="Invoke one tool")
    call.add_argument("name", choices=[t["name"] for t in TOOLS])
    call.add_argument("--args-json", default="{}", help="JSON object of tool arguments")
    args = parser.parse_args(argv)
    if args.cmd == "list-tools":
        print(json.dumps({"tools": TOOLS}, indent=2))
        return 0
    payload = json.loads(args.args_json)
    result = call_tool(args.name, payload)
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())