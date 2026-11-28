import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ReplayEvidenceTest(unittest.TestCase):
    def test_recorded_decisions_reproduce(self) -> None:
        r = subprocess.run([sys.executable, str(ROOT / "scripts/replay_evidence.py")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
