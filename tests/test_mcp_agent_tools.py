"""Tests for MCP-shaped agent tool CLI."""
from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "mcp_agent_tools.py"


class McpAgentToolsTest(unittest.TestCase):
    def test_list_tools(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "list-tools"],
            capture_output=True,
            text=True,
            check=True,
        )
        data = json.loads(proc.stdout)
        names = {t["name"] for t in data["tools"]}
        self.assertIn("toggle_wars_closed_loop_demo", names)

    def test_closed_loop_demo_tool(self) -> None:
        env = {"FLAGSMITH_FORCE_MOCK": "1"}
        proc = subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "call-tool",
                "toggle_wars_closed_loop_demo",
                "--args-json",
                "{}",
            ],
            capture_output=True,
            text=True,
            check=True,
            env={**dict(__import__("os").environ), **env},
        )
        data = json.loads(proc.stdout)
        self.assertEqual(data["mode"], "mock")
        self.assertTrue(data["rollout"]["approve_token_required"])


if __name__ == "__main__":
    unittest.main()