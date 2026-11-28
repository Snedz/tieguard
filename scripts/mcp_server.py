#!/usr/bin/env python3
"""TieGuard as a real MCP server (stdio, newline-delimited JSON-RPC 2.0).

Add it to a coding agent, for example Claude Code:

    claude mcp add tieguard -- python3 /path/to/repo/scripts/mcp_server.py

Every tool here is read-only. The server never reads an approve token and never
PATCHes a Flagsmith feature state. The agent proposes; a person applies the
rollout with scripts/apply_approved_rollout.py and their own token.
Stdlib only. Logs go to stderr so stdout stays pure JSON-RPC.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, TextIO

_ROOT = Path(__file__).resolve().parents[1]
for _p in (_ROOT, _ROOT / "scripts"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

from closed_loop.guard_checks import diagnose  # noqa: E402
from closed_loop.flagsmith_results import FlagsmithResultsClient, VariationStats  # noqa: E402
from closed_loop.loop import ClosedLoopEngine  # noqa: E402
from mcp_agent_tools import TOOLS as LEGACY_TOOLS, call_tool as legacy_call  # noqa: E402

SERVER_INFO = {"name": "tieguard", "version": "0.2.0"}
DEFAULT_PROTOCOL = "2025-06-18"
APPLY_NOTE = (
    "This MCP server never writes Flagsmith. A human applies the rollout with "
    "scripts/apply_approved_rollout.py and their own FLAGSMITH_ROLLOUT_APPROVE_TOKEN."
)

_VARIANTS_SCHEMA = {
    "type": "array",
    "description": "Per-variant results, e.g. from Flagsmith Experimentation official results.",
    "items": {
        "type": "object",
        "properties": {
            "key": {"type": "string"},
            "conversions": {"type": "integer", "minimum": 0},
            "exposures": {"type": "integer", "minimum": 0},
        },
        "required": ["key", "conversions", "exposures"],
    },
}

NEW_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "diagnose_experiment",
        "description": (
            "Check experiment results for four setup mistakes before anyone reads the lift: "
            "sample-ratio mismatch, peeking, underpowered sample, metric/goal mismatch. Read-only."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "variants": _VARIANTS_SCHEMA,
                "hypothesis_text": {"type": "string"},
                "metric_event": {"type": "string"},
                "expected_weights": {"type": "object", "additionalProperties": {"type": "number"}},
                "min_exposures": {"type": "integer", "default": 500},
                "looks": {"type": "integer", "default": 1},
                "planned_looks": {"type": "integer", "default": 1},
            },
            "required": ["variants"],
        },
    },
    {
        "name": "propose_rollout",
        "description": (
            "Bayesian win probability + TieGuard, then a dry-run rollout proposal for the "
            "flag. Any doctor error blocks the promote. Never writes; a human must approve."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "variants": _VARIANTS_SCHEMA,
                "control_key": {"type": "string", "default": "control"},
                "feature_key": {"type": "string", "default": "checkout_cta"},
                "win_threshold": {"type": "number", "default": 0.95},
                "min_exposures": {"type": "integer", "default": 500},
                "hypothesis_text": {"type": "string"},
                "metric_event": {"type": "string"},
            },
            "required": ["variants"],
        },
    },
]

TOOLS: List[Dict[str, Any]] = list(LEGACY_TOOLS) + NEW_TOOLS


def _stats(arguments: Dict[str, Any]) -> List[VariationStats]:
    rows = arguments.get("variants")
    if not isinstance(rows, list) or len(rows) < 2:
        raise ValueError("variants must be a list with a control and at least one variant")
    return [
        VariationStats(key=str(r["key"]), conversions=int(r["conversions"]), exposures=int(r["exposures"]))
        for r in rows
    ]


def _diagnose(arguments: Dict[str, Any], stats: List[VariationStats]) -> List[Dict[str, Any]]:
    findings = diagnose(
        stats,
        expected_weights=arguments.get("expected_weights"),
        hypothesis_text=str(arguments.get("hypothesis_text", "")),
        metric_event=str(arguments.get("metric_event", "")),
        looks=int(arguments.get("looks", 1)),
        min_exposures=int(arguments.get("min_exposures", 500)),
        planned_looks=int(arguments.get("planned_looks", 1)),
    )
    return [f.to_dict() for f in findings]


def tool_diagnose(arguments: Dict[str, Any]) -> Dict[str, Any]:
    stats = _stats(arguments)
    return {"findings": _diagnose(arguments, stats), "wrote_flagsmith": False}


def tool_propose_rollout(arguments: Dict[str, Any]) -> Dict[str, Any]:
    stats = _stats(arguments)
    engine = ClosedLoopEngine(
        FlagsmithResultsClient(base_url="http://127.0.0.1:8000"),
        win_threshold=float(arguments.get("win_threshold", 0.95)),
        min_exposures_per_arm=int(arguments.get("min_exposures", 500)),
    )
    proposal = engine.propose_next_variant(stats, control_key=arguments.get("control_key", "control"))
    doctor = _diagnose(arguments, stats)
    blocked = [f["code"] for f in doctor if f.get("severity") == "error"]
    dry = engine.apply_flag_change(proposal, feature_key=str(arguments.get("feature_key", "checkout_cta")))
    payload = dict(dry.payload)
    if blocked and payload.get("action") != "continue_experiment":
        payload["action"] = "do_not_promote"
        payload["blocked_by_doctor"] = blocked
    return {
        "proposal": proposal.to_json_dict(),
        "rollout_dry_run": {"dry_run": dry.dry_run, "action": dry.action, "payload": payload},
        "doctor": doctor,
        "human_approval_required": True,
        "wrote_flagsmith": False,
        "note": APPLY_NOTE,
    }


HANDLERS: Dict[str, Callable[[Dict[str, Any]], Dict[str, Any]]] = {
    "diagnose_experiment": tool_diagnose,
    "propose_rollout": tool_propose_rollout,
}


def call(name: str, arguments: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if name in HANDLERS:
        return HANDLERS[name](arguments or {})
    return legacy_call(name, arguments or {})


def _ok(msg_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _err(msg_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle(message: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Handle one JSON-RPC message. Returns None for notifications."""
    method = message.get("method", "")
    msg_id = message.get("id")
    params = message.get("params") or {}
    if method.startswith("notifications/") or (msg_id is None and "method" in message):
        return None
    if method == "initialize":
        return _ok(msg_id, {
            "protocolVersion": params.get("protocolVersion") or DEFAULT_PROTOCOL,
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        })
    if method == "ping":
        return _ok(msg_id, {})
    if method == "tools/list":
        return _ok(msg_id, {"tools": TOOLS})
    if method == "tools/call":
        name = params.get("name", "")
        if name not in {t["name"] for t in TOOLS}:
            return _err(msg_id, -32602, f"unknown tool: {name}")
        try:
            result = call(name, params.get("arguments"))
            text, is_error = json.dumps(result, indent=2), False
        except Exception as exc:  # report tool failures to the agent, keep serving
            text, is_error = f"{type(exc).__name__}: {exc}", True
        return _ok(msg_id, {"content": [{"type": "text", "text": text}], "isError": is_error})
    return _err(msg_id, -32601, f"method not found: {method}")


def main(stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> int:
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            reply: Optional[Dict[str, Any]] = _err(None, -32700, "parse error")
        else:
            reply = handle(message) if isinstance(message, dict) else _err(None, -32600, "invalid request")
        if reply is not None:
            stdout.write(json.dumps(reply) + "\n")
            stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
