"""Doctor-apply demo script: fixture only, human-gated, no Flagsmith write."""
from __future__ import annotations

import json
import stat
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "demo_doctor_apply.py"


class DemoDoctorApplyTest(unittest.TestCase):
    def test_script_is_safe_and_wires_the_gate(self) -> None:
        self.assertTrue(SCRIPT.is_file())
        self.assertTrue(SCRIPT.stat().st_mode & stat.S_IXUSR)
        text = SCRIPT.read_text(encoding="utf-8")
        self.assertIn("wrote_flagsmith", text)
        self.assertIn("metric_goal_mismatch", text)
        self.assertIn("labelled_fixture_not_live_flagsmith", text)
        self.assertNotIn("echo $", text)

    def test_fixture_apply_is_dry_then_no_write(self) -> None:
        import sys

        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from scripts.demo_doctor_apply import run

        record = run(approve_token="human-yes")
        self.assertEqual(record["finding"]["code"], "metric_goal_mismatch")
        self.assertTrue(record["without_token"]["dry_run"])
        self.assertFalse(record["with_token"]["wrote_flagsmith"])
        self.assertFalse(record["with_token"]["applied"])
        self.assertEqual(record["source"], "labelled_fixture_not_live_flagsmith")
        blob = json.dumps(record)
        self.assertNotIn("human-yes", blob)


if __name__ == "__main__":
    unittest.main()
