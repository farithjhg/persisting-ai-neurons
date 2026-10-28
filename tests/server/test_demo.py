import contextlib
import io
from pathlib import Path
import runpy
import unittest

from server.support import ADMIN, NAME, TOKEN, Running


DEMO = runpy.run_path(str(Path(__file__).resolve().parents[2] / "demo-brain-server.py"))


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.running = Running(seeded=False)
        self.addCleanup(self.running.close)
        host, port = self.running.server.server_address
        self.client = DEMO["DemoClient"](f"http://{host}:{port}", NAME, TOKEN, ADMIN)

    def test_http_demo_changes_ranking_without_changing_priors_and_enforces_constraint(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            result = DEMO["run_demo"](self.client)
        self.assertEqual(result["baseline"]["winner"]["item"], "solution:restart-app")
        self.assertEqual(result["learned"]["winner"]["item"], "solution:rebuild-cache")
        self.assertAlmostEqual(result["learned"]["winner"]["learned"], 1.0, places=4)
        self.assertEqual(result["guarded"]["winner"]["item"], "solution:restart-app")
        self.assertEqual(result["guarded"]["vetoed"][0]["item"], "solution:rebuild-cache")
        self.assertIn("SCRIPTED feedback", output.getvalue())
        self.assertIn("LEARN", output.getvalue())
        self.assertIn("PASS:", output.getvalue())
        self.assertNotIn(TOKEN, output.getvalue())
        self.assertNotIn(ADMIN, output.getvalue())
        status, payload, _ = self.running.call("GET", f"/v1/brains/{NAME}/episodes")
        self.assertEqual(status, 200)
        self.assertEqual(len(payload["episodes"]), DEMO["ITERATIONS"] + 3)
        self.assertTrue(all(episode["status"] == "closed" for episode in payload["episodes"]))
        before = self.running.graph.stats()
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(DEMO["DemoError"], "not empty"):
            DEMO["run_demo"](self.client)
        self.assertEqual(self.running.graph.stats(), before)

    def test_existing_fact_is_not_overwritten(self):
        self.running.graph.add_node("issue:slow-sync", "issue", "fact", name="Keep this")
        before = self.running.graph.stats()
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(DEMO["DemoError"], "not empty"):
            DEMO["run_demo"](self.client)
        self.assertEqual(self.running.graph.stats(), before)
        self.assertEqual(self.running.graph.node("issue:slow-sync").props, {"name": "Keep this"})

    def test_brain_with_only_episode_history_is_not_empty(self):
        self.running.call("POST", f"/v1/brains/{NAME}/episodes", {"kind": "existing"})
        before = self.running.graph.stats()
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(DEMO["DemoError"], "not empty"):
            DEMO["run_demo"](self.client)
        self.assertEqual(self.running.graph.stats(), before)

    def test_invalid_iteration_count_does_not_seed(self):
        with self.assertRaisesRegex(DEMO["DemoError"], "at least three"):
            DEMO["run_demo"](self.client, iterations=0)
        self.assertEqual(self.running.graph.stats(), {})

    def test_wrong_admin_token_does_not_seed(self):
        self.client.admin_token = "incorrect"
        with contextlib.redirect_stdout(io.StringIO()), self.assertRaisesRegex(DEMO["DemoError"], "401"):
            DEMO["run_demo"](self.client)
        self.assertEqual(self.running.graph.stats(), {})

    def test_malformed_token_is_rejected_without_exposing_it(self):
        token = "private-token\ninvalid-header"
        with self.assertRaises(DEMO["DemoError"]) as caught:
            DEMO["DemoClient"]("http://127.0.0.1:8001", NAME, token, ADMIN)
        self.assertNotIn(token, str(caught.exception))
        self.assertIn("printable ASCII", str(caught.exception))