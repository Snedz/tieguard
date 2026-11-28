"""Stack detection — mock when Docker absent or FORCE_MOCK set."""

from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from flagsmith_stack import compose_hint, detect_stack_mode, force_mock_requested, health_reachable


class FlagsmithStackTest(unittest.TestCase):
    def test_force_mock_env(self) -> None:
        with mock.patch.dict(os.environ, {"FLAGSMITH_FORCE_MOCK": "1"}, clear=False):
            self.assertTrue(force_mock_requested())
            self.assertEqual(detect_stack_mode("http://127.0.0.1:8000"), "mock")

    def test_no_docker_is_mock(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("FLAGSMITH_FORCE_MOCK", None)
        with mock.patch("flagsmith_stack.docker_daemon_reachable", return_value=False):
            self.assertEqual(detect_stack_mode("http://127.0.0.1:8000"), "mock")

    def test_cli_without_daemon_is_mock(self) -> None:
        with mock.patch("flagsmith_stack.docker_daemon_reachable", return_value=False):
            with mock.patch("flagsmith_stack.docker_cli_available", return_value=True):
                self.assertEqual(detect_stack_mode("http://127.0.0.1:8000"), "mock")

    def test_compose_hint_documents_host_network(self) -> None:
        hint = compose_hint()
        self.assertIn("host-network", hint)
        self.assertIn("try_live_compose", hint)

    def test_health_reachable_treats_json_401_as_live(self) -> None:
        import io
        import urllib.error

        def fake_urlopen(req, timeout=3.0):  # noqa: ARG001
            if req.full_url.endswith("/api/v1/health/"):
                payload = io.BytesIO(b'{"detail":"no auth"}')
                raise urllib.error.HTTPError(
                    req.full_url, 401, "Unauthorized", {}, payload
                )
            raise urllib.error.URLError("nope")

        with mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            self.assertTrue(health_reachable("http://127.0.0.1:8000"))


if __name__ == "__main__":
    unittest.main()