"""The admin token: its own routes, its own environment variable, never the brain token's and never the CLI's."""

import http.client
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.parse

from neurons import open_brain

from server.support import A, ADMIN, NAME, TOKEN, Running

B = f"/v1/brains/{NAME}"
ADMIN_ROUTES = [("GET", f"{A}/facts", None), ("GET", f"{A}/facts/drink%3Atea", None),
                ("PUT", f"{A}/facts/drink%3Atea", {"type": "drink"}), ("DELETE", f"{A}/facts/drink%3Atea", None),
                ("PUT", f"{A}/facts/cake%3Acarrot/synapses/pairs_with/drink%3Aespresso", {}),
                ("DELETE", f"{A}/facts/cake%3Acarrot/synapses/pairs_with/drink%3Aespresso", None),
                ("GET", f"{A}/nowhere", None), ("POST", f"{A}/facts", {"id": "x"})]
BRAIN_ROUTES = [("GET", "/v1/health", None), ("GET", B, None), ("GET", f"{B}/episodes", None),
                ("POST", f"{B}/episodes", {"kind": "visit"}), ("GET", "/v1/nowhere", None)]
REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class AdminAuthTest(unittest.TestCase):
    admin_token = ADMIN

    def setUp(self):
        self.srv = Running(admin_token=self.admin_token)

    def tearDown(self):
        self.srv.close()

    def assertError(self, result, status, code):
        s, p, h = result
        self.assertEqual(s, status, p)
        self.assertIsInstance(p, dict)
        self.assertEqual(p.get("code"), code, p)
        self.assertIsInstance(p.get("error"), str)
        return p


class NoAdminTokenConfiguredTest(AdminAuthTest):
    admin_token = None

    def test_every_admin_route_is_forbidden_and_names_the_variable(self):
        for method, path, body in ADMIN_ROUTES:
            for token in (ADMIN, TOKEN, None):
                with self.subTest(route=f"{method} {path}", token=token):
                    p = self.assertError(self.srv.call(method, path, body=body, token=token), 403, "forbidden")
                    self.assertIn("NEURONS_ADMIN_TOKEN", p["error"])

    def test_the_episode_routes_keep_serving(self):
        self.assertEqual(self.srv.call("GET", "/v1/health")[:2], (200, {"ok": True}))
        self.assertEqual(self.srv.call("GET", B)[0], 200)
        self.assertEqual(self.srv.call("POST", f"{B}/episodes", body={"kind": "visit"})[0], 201)

    def test_an_empty_admin_token_counts_as_none(self):
        empty = Running(admin_token="")
        try:
            self.assertError(empty.call("GET", f"{A}/facts", token=""), 403, "forbidden")
        finally:
            empty.close()


class TwoTokensTest(AdminAuthTest):
    def test_admin_routes_take_the_admin_token_only(self):
        for method, path, body in ADMIN_ROUTES:
            for token in (TOKEN, None, "wrong", ADMIN + "x", ADMIN[:-1]):
                with self.subTest(route=f"{method} {path}", token=token):
                    self.assertError(self.srv.call(method, path, body=body, token=token), 401, "unauthorized")

    def test_episode_routes_and_health_refuse_the_admin_token(self):
        non_health = [(m, p, b) for m, p, b in BRAIN_ROUTES if p != "/v1/health"]
        for method, path, body in non_health:
            with self.subTest(route=f"{method} {path}"):
                self.assertError(self.srv.call(method, path, body=body, token=ADMIN), 401, "unauthorized")

    def test_health_is_open_to_any_token_including_admin(self):
        # Health bypasses auth; even the admin token (or no token) gets 200.
        self.assertEqual(self.srv.call("GET", "/v1/health", token=ADMIN)[:2], (200, {"ok": True}))
        self.assertEqual(self.srv.call("GET", "/v1/health", token=None)[:2], (200, {"ok": True}))

    def test_the_right_token_of_the_two_serves(self):
        s, p, _ = self.srv.call("GET", f"{A}/facts?type=drink", token=ADMIN)
        self.assertEqual(s, 200, p)
        self.assertEqual(p["total"], 3)
        self.assertEqual(self.srv.call("GET", "/v1/health")[0], 200)

    def test_the_token_verdict_comes_before_the_404(self):
        self.assertError(self.srv.call("GET", f"{A}/nowhere", token=TOKEN), 401, "unauthorized")
        self.assertError(self.srv.call("GET", f"{A}/nowhere", token=ADMIN), 404, "not_found")
        self.assertError(self.srv.call("GET", f"/v1/brains/other/admin/facts", token=ADMIN), 404, "not_found")

    def test_an_admin_route_logs_one_line_naming_its_op_and_never_a_token(self):
        with self.assertLogs("neurons.server", level="INFO") as logged:
            self.srv.call("GET", f"{A}/facts?type=drink", token=ADMIN)
            self.srv.call("GET", f"{A}/facts", token=TOKEN)
            self.srv.call("PUT", f"{A}/facts/drink%3Atea", body={"type": "drink", "props": {"name": "Tea"}}, token=ADMIN)
        lines = [r.getMessage() for r in logged.records]
        self.assertEqual(len(lines), 3)
        records = [json.loads(line) for line in lines]
        self.assertEqual([r["op"] for r in records], ["admin.facts.list", "admin.facts.list", "admin.facts.declare"])
        self.assertEqual([r["status"] for r in records], [200, 401, 201])
        self.assertEqual([r["brain"] for r in records], [NAME] * 3)
        self.assertEqual([r["episode"] for r in records], [None] * 3)
        for line in lines:
            for secret in (ADMIN, TOKEN, "Tea"):
                self.assertNotIn(secret, line)

    def test_make_server_refuses_a_malformed_admin_token(self):
        from neurons.server import make_server
        for bad in ("töken", " admin", "admin\n", TOKEN):  # the brain token must not open the admin routes
            with self.subTest(token=bad), self.assertRaises(ValueError):
                make_server(self.srv.graph, TOKEN, NAME, port=0, admin_token=bad)


class AdminCliTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="neurons-admin-cli-")
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
                p.wait(5)
            for stream in (p.stdout, p.stderr):
                if stream:
                    stream.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def env(self, admin="cli-admin"):
        env = {k: v for k, v in os.environ.items() if k not in ("NEURONS_BRAIN_TOKEN", "NEURONS_ADMIN_TOKEN")}
        env["PYTHONPATH"] = REPO
        env["NEURONS_BRAIN_TOKEN"] = "cli-brain"
        if admin is not None:
            env["NEURONS_ADMIN_TOKEN"] = admin
        return env

    def start(self, admin="cli-admin"):
        p = subprocess.Popen([sys.executable, "-m", "neurons.server", "--brain", self.dir, "--port", "0"],
                             env=self.env(admin), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.procs.append(p)
        line = p.stdout.readline()
        self.assertTrue(line, f"no listening line; stderr: {p.stderr.read() if p.poll() is not None else ''}")
        return p, urllib.parse.urlsplit(json.loads(line)["listening"])

    def call(self, url, method, path, body=None, token="cli-admin"):
        conn = http.client.HTTPConnection(url.hostname, url.port, timeout=10)
        try:
            headers = {"Authorization": f"Bearer {token}"} if token else {}
            data = None
            if body is not None:
                data, headers["Content-Type"] = json.dumps(body).encode(), "application/json"
            conn.request(method, path, body=data, headers=headers)
            r = conn.getresponse()
            return r.status, json.loads(r.read())
        finally:
            conn.close()

    def test_the_admin_token_never_comes_from_the_command_line(self):
        run = subprocess.run([sys.executable, "-m", "neurons.server", "--brain", self.dir, "--port", "0",
                              "--admin-token", "x"], env=self.env(), capture_output=True, text=True, timeout=20)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("--admin-token", run.stderr)

    def test_an_admin_token_equal_to_the_brain_token_is_refused_at_start(self):
        run = subprocess.run([sys.executable, "-m", "neurons.server", "--brain", self.dir, "--port", "0"],
                             env=self.env(admin="cli-brain"), capture_output=True, text=True, timeout=20)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("NEURONS_ADMIN_TOKEN", run.stderr)

    def test_a_non_ascii_admin_token_is_refused_at_start(self):
        run = subprocess.run([sys.executable, "-m", "neurons.server", "--brain", self.dir, "--port", "0"],
                             env=self.env(admin="tök"), capture_output=True, text=True, timeout=20)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("NEURONS_ADMIN_TOKEN", run.stderr)

    def test_without_the_variable_the_admin_routes_are_forbidden_and_the_rest_serves(self):
        p, url = self.start(admin=None)
        got = []
        reader = threading.Thread(target=lambda: got.append(p.stderr.readline()), daemon=True)
        reader.start()
        reader.join(5)
        self.assertIn("NEURONS_ADMIN_TOKEN", got[0] if got else "(nothing on stderr within 5 s)")
        name = os.path.basename(self.dir)
        self.assertEqual(self.call(url, "GET", f"/v1/brains/{name}/admin/facts")[0], 403)
        self.assertEqual(self.call(url, "GET", "/v1/health", token="cli-brain")[0], 200)

    def test_declarations_through_the_cli_survive_sigterm(self):
        p, url = self.start()
        name = os.path.basename(self.dir)
        s, body = self.call(url, "PUT", f"/v1/brains/{name}/admin/facts/drink%3Atea", {"type": "drink"})
        self.assertEqual(s, 201, body)
        self.assertEqual(self.call(url, "GET", f"/v1/brains/{name}/admin/facts", token="cli-brain")[0], 401)
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(10), 0, p.stderr.read())
        err = p.stderr.read()
        self.assertNotIn("cli-admin", err)
        g = open_brain(self.dir, durable=False)
        try:
            self.assertEqual(g.node("drink:tea").type, "drink")
        finally:
            g.log.close()


if __name__ == "__main__":
    unittest.main()
