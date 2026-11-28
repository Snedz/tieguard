"""One-command bootstrap script contract."""
from __future__ import annotations

import stat
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "bootstrap_local.sh"


class BootstrapLocalTest(unittest.TestCase):
    def test_script_is_executable_and_safe(self) -> None:
        self.assertTrue(SCRIPT.is_file())
        mode = SCRIPT.stat().st_mode
        self.assertTrue(mode & stat.S_IXUSR)
        text = SCRIPT.read_text(encoding='utf-8')
        self.assertIn("docker-compose.host-network.yml", text)
        self.assertIn("no secrets printed", text.lower())
        self.assertIn(".env.example", text)
        self.assertNotIn("echo $FLAGSMITH_API_TOKEN", text)
        self.assertIn("FLAGSMITH_FORCE_MOCK", text)
        self.assertIn("missing or still a placeholder", text)
        self.assertIn("--stop", text)
        self.assertIn("--reset-volumes", text)
        self.assertIn("flagsmith:2.291.0", text)
        self.assertIn("postgres:15.5-alpine", text)
        self.assertIn("keeps .env", text)
        # Must never print token values.
        self.assertNotIn("echo $", text)


if __name__ == "__main__":
    unittest.main()
