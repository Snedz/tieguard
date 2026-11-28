"""Demo script smoke — closed-loop rollout JSON contract."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "demo_closed_loop_rollout.py"


class DemoClosedLoopRolloutTest(unittest.TestCase):
    def test_runs_mock_mode(self) -> None:
        proc = subprocess.run(
            ["python3", str(SCRIPT)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
            env={"FLAGSMITH_API_URL": "http://127.0.0.1:1"},
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertEqual(payload["mode"], "mock")
        self.assertTrue(payload["rollout"]["dry_run"])
        self.assertIn("set_default_variation", payload["rollout"]["payload"])
        self.assertGreater(payload["proposal"]["win_probability"], 0.5)


if __name__ == "__main__":
    unittest.main()