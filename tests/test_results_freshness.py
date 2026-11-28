import unittest

from closed_loop.flagsmith_results import FlagsmithResultsClient, _results_meta


def _body(as_of, requested, n_control=100):
    return {"results": {"as_of": as_of, "refresh_requested_at": requested, "payload": {
        "srm_p_value": None,
        "metrics": [{"variants": {"control": {"n": n_control, "sum": 10.0}, "variant_b": {"n": 100, "sum": 20.0}},
                     "inference": {"variant_b": {"chance_to_win": 0.97}}}]}}}


class FreshnessTest(unittest.TestCase):
    def test_meta_reports_flagsmith_own_numbers(self) -> None:
        meta = _results_meta(_body("2026-11-28T10:00:05Z", "2026-11-28T10:00:00Z"))
        self.assertTrue(meta["fresh"])
        self.assertEqual(meta["flagsmith_chance_to_win"], {"variant_b": 0.97})
        self.assertIsNone(meta["flagsmith_srm_p_value"])

    def test_stale_snapshot_is_not_accepted_after_a_refresh_request(self) -> None:
        calls = {"get": 0}

        def http(method, url, headers, body):
            if method == "POST":
                return 202, {}
            calls["get"] += 1
            if calls["get"] < 3:  # the previous snapshot is served while the refresh is computed
                return 200, _body("2026-11-28T09:00:00Z", "2026-11-28T10:00:00Z", n_control=50)
            return 200, _body("2026-11-28T10:00:03Z", "2026-11-28T10:00:00Z", n_control=100)

        client = FlagsmithResultsClient("http://x", "t", http_request=http)
        stats = client.get_experiment_results("envkey", experiment_id=1, refresh_wait_s=0, refresh_attempts=5)
        self.assertEqual(calls["get"], 3)
        self.assertEqual({s.key: s.exposures for s in stats}["control"], 100)
        self.assertTrue(client.last_meta["fresh"])

    def test_never_fresh_raises_instead_of_deciding_on_old_data(self) -> None:
        def http(method, url, headers, body):
            if method == "POST":
                return 202, {}
            return 200, _body("2026-11-28T09:00:00Z", "2026-11-28T10:00:00Z")

        client = FlagsmithResultsClient("http://x", "t", http_request=http)
        with self.assertRaises(RuntimeError):
            client.get_experiment_results("envkey", experiment_id=1, refresh_wait_s=0, refresh_attempts=3)


if __name__ == "__main__":
    unittest.main()
