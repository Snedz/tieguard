"""Real MCP stdio server: handshake, tool catalog, read-only tools, subprocess round trip."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

os.environ["FLAGSMITH_FORCE_MOCK"] = "1"
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))

import mcp_server  # noqa: E402

WIN = [
    {"key": "control", "conversions": 30, "exposures": 3000},
    {"key": "variant_b", "conversions": 45, "exposures": 3000},
]
SRM = [
    {"key": "control", "conversions": 40, "exposures": 802},
    {"key": "variant_b", "conversions": 30, "exposures": 202},
]


def _call(name: str, arguments: dict) -> dict:
    reply = mcp_server.handle({"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                               "params": {"name": name, "arguments": arguments}})
    assert reply is not None
    return reply["result"]


class McpServerTest(unittest.TestCase):
    def test_initialize(self) -> None:
        r = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                               "params": {"protocolVersion": "2025-06-18"}})
        self.assertEqual(r["result"]["serverInfo"]["name"], "tieguard")
        self.assertEqual(r["result"]["protocolVersion"], "2025-06-18")
        self.assertIn("tools", r["result"]["capabilities"])

    def test_notification_has_no_reply(self) -> None:
        self.assertIsNone(mcp_server.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))

    def test_tools_list(self) -> None:
        r = mcp_server.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        names = {t["name"] for t in r["result"]["tools"]}
        for n in ("toggle_wars_stack_status", "toggle_wars_author_pipeline",
                  "toggle_wars_closed_loop_demo", "diagnose_experiment", "propose_rollout"):
            self.assertIn(n, names)

    def test_propose_rollout_is_dry_run(self) -> None:
        res = _call("propose_rollout", {"variants": WIN})
        self.assertFalse(res["isError"])
        body = json.loads(res["content"][0]["text"])
        self.assertTrue(body["rollout_dry_run"]["dry_run"])
        self.assertTrue(body["human_approval_required"])
        self.assertFalse(body["wrote_flagsmith"])
        self.assertEqual(body["proposal"]["winning_key"], "variant_b")

    def test_doctor_blocks_promote_on_srm(self) -> None:
        body = json.loads(_call("propose_rollout", {"variants": SRM})["content"][0]["text"])
        codes = [f["code"] for f in body["doctor"]]
        self.assertIn("sample_ratio_mismatch", codes)
        self.assertNotEqual(body["rollout_dry_run"]["payload"]["action"], "promote_winner_as_default")

    def test_diagnose_srm(self) -> None:
        body = json.loads(_call("diagnose_experiment", {"variants": SRM})["content"][0]["text"])
        self.assertIn("sample_ratio_mismatch", [f["code"] for f in body["findings"]])

    def test_bad_arguments_are_tool_errors(self) -> None:
        self.assertTrue(_call("propose_rollout", {"variants": []})["isError"])

    def test_unknown_method(self) -> None:
        r = mcp_server.handle({"jsonrpc": "2.0", "id": 3, "method": "resources/list"})
        self.assertEqual(r["error"]["code"], -32601)

    def test_server_never_reads_approve_tokens(self) -> None:
        src = (ROOT / "scripts" / "mcp_server.py").read_text(encoding="utf-8")
        self.assertNotIn("os.environ", src)
        self.assertNotIn("getenv", src)

    def test_stdio_round_trip(self) -> None:
        lines = [
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            "not json",
        ]
        stdin = "\n".join(x if isinstance(x, str) else json.dumps(x) for x in lines) + "\n"
        proc = subprocess.run([sys.executable, str(ROOT / "scripts" / "mcp_server.py")],
                              input=stdin, capture_output=True, text=True, timeout=60, check=True)
        out = [json.loads(x) for x in proc.stdout.splitlines() if x.strip()]
        self.assertEqual(len(out), 3)
        self.assertEqual(out[0]["id"], 1)
        self.assertEqual(out[1]["id"], 2)
        self.assertEqual(out[2]["error"]["code"], -32700)


if __name__ == "__main__":
    unittest.main()
