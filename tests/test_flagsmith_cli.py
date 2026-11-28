import unittest

from closed_loop.flagsmith_cli import host_env_name, parse_cli_output


class CliTransportTest(unittest.TestCase):
    def test_host_env_name_follows_cli_rule(self) -> None:
        self.assertEqual(host_env_name("http://127.0.0.1:8000"), "FLAGSMITH_API_KEY_127_0_0_1_8000")
        self.assertEqual(host_env_name("https://flagsmith-staging.com:8000"), "FLAGSMITH_API_KEY_flagsmith--staging_com_8000")

    def test_parse_success_with_headers(self) -> None:
        out = 'HTTP/1.1 200 OK\nContent-Type: application/json\n\n{"a": 1}'
        self.assertEqual(parse_cli_output(out, "", 0), (200, {"a": 1}))

    def test_parse_202_empty_body(self) -> None:
        self.assertEqual(parse_cli_output("HTTP/1.1 202 Accepted\nContent-Length: 0\n\n", "", 0), (202, {}))

    def test_parse_error_status_from_stderr(self) -> None:
        status, body = parse_cli_output('{"detail":"nope"}', "Error: GET http://x/ returned 404 Not Found", 1)
        self.assertEqual((status, body), (404, {"detail": "nope"}))


if __name__ == "__main__":
    unittest.main()
