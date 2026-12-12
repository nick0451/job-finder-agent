import example_config  # noqa: F401  (must run before job_finder_agent reads settings)
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from job_finder_agent import api


def run(*argv):
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = api.main(list(argv))
    return code, json.loads(buffer.getvalue())


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.log_path = Path(self.temp_dir.name) / "decision_log.json"
        patcher = mock.patch.object(api, "DECISION_LOG_PATH", self.log_path)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.temp_dir.cleanup)

    def test_rank_demo_feed_returns_cards_with_keys_and_counts(self):
        code, payload = run("rank", "--feed", "demo", "--role-focus", "all")
        self.assertEqual(code, 0)
        self.assertEqual(payload["feed"], "Demo feed")
        self.assertTrue(payload["jobs"])
        first = payload["jobs"][0]
        for field in ("key", "score", "reasons", "breakdown", "status", "location_status"):
            self.assertIn(field, first)
        self.assertEqual(payload["counts"]["shown"], len(payload["jobs"]))

    def test_decisions_follow_dashboard_rules_and_keep_audit(self):
        key = "systems engineer|acme|remote"
        run("decide", "--key", key, "--action", "approve")
        run("decide", "--key", key, "--action", "reject")
        saved = json.loads(self.log_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["rejected"], [key])
        self.assertEqual(saved["approved"], [])
        self.assertEqual([entry["action"] for entry in saved["audit"]], ["approve", "reject"])

        run("decide", "--key", key, "--action", "clear")
        saved = json.loads(self.log_path.read_text(encoding="utf-8"))
        self.assertEqual(saved["rejected"], [])
        self.assertEqual(len(saved["audit"]), 3)

    def test_work_type_filters_remote_and_onsite(self):
        _, everything = run("rank", "--feed", "demo", "--role-focus", "all")
        _, remote = run("rank", "--feed", "demo", "--role-focus", "all", "--work-type", "remote")
        _, onsite = run("rank", "--feed", "demo", "--role-focus", "all", "--work-type", "onsite")
        self.assertTrue(all(job["remote"] for job in remote["jobs"]))
        self.assertFalse(any(job["remote"] for job in onsite["jobs"]))
        self.assertEqual(remote["counts"]["hidden_work_type"] + onsite["counts"]["hidden_work_type"], everything["counts"]["in_feed"])

    def test_set_area_saves_zip_radius_and_nearest_town(self):
        config = Path(self.temp_dir.name) / "search_config.json"
        config.write_text(json.dumps({"location": "Denver, CO", "radius_miles": 50, "queries": []}), encoding="utf-8")
        from job_finder_agent.live_sources import save_search_area
        result = save_search_area("80302", 30, config)
        saved = json.loads(config.read_text(encoding="utf-8"))
        self.assertEqual(saved["home_zip"], "80302")
        self.assertEqual(saved["radius_miles"], 30)
        self.assertEqual(saved["location"], "Boulder, CO")
        self.assertEqual(saved["queries"], [])
        self.assertEqual(result["location"], "Boulder, CO")
        with self.assertRaises(ValueError):
            save_search_area("80302", 35, config)
        with self.assertRaises(ValueError):
            save_search_area("00000", 30, config)

    def test_feed_names_cannot_escape_snapshot_folder(self):
        code, payload = run("rank", "--feed", "../decision_log.json")
        self.assertEqual(code, 1)
        self.assertIn("Unknown feed", payload["error"])


if __name__ == "__main__":
    unittest.main()
