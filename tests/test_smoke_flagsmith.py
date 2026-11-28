"""Unit tests for smoke_flagsmith helpers (no Docker required)."""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "smoke_flagsmith", ROOT / "scripts" / "smoke_flagsmith.py"
)
assert _SPEC and _SPEC.loader
_mod = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _mod
_SPEC.loader.exec_module(_mod)


class SmokeFlagsmithTest(unittest.TestCase):
    def test_bayesian_demo_variant_leading(self) -> None:
        p = _mod.bayesian_win_probability(40, 1000, 55, 1000)
        self.assertGreater(p, 0.5)

    def test_bayesian_tie_near_half(self) -> None:
        p = _mod.bayesian_win_probability(50, 1000, 50, 1000)
        self.assertGreater(p, 0.3)
        self.assertLess(p, 0.7)


if __name__ == "__main__":
    unittest.main()