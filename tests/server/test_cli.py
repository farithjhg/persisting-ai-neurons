"""``python -m neurons.server`` as a process: where it listens, where the token comes from, a clean SIGTERM."""

import http.client
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse

from neurons import EpisodeBrain, open_brain

from server.support import seed

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class CliTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="neurons-cli-")
        g = seed(open_brain(self.dir, durable=False))
        self.episode = EpisodeBrain(g).open_episode("visit", context={"table": "4"})
        g.log.close()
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

    def env(self, token="cli-token"):
        env = {k: v for k, v in os.environ.items() if k != "NEURONS_BRAIN_TOKEN"}
        env["PYTHONPATH"] = REPO
        if token is not None:
            env["NEURONS_BRAIN_TOKEN"] = token
        return env

    def start(self, *args, token="cli-token"):
        p = subprocess.Popen([sys.executable, "-m", "neurons.server", "--brain", self.dir, "--port", "0", *args],
                             env=self.env(token), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.procs.append(p)
        line = p.stdout.readline()
        self.assertTrue(line, f"no listening line; stderr: {p.stderr.read() if p.poll() is not None else ''}")
        url = urllib.parse.urlsplit(json.loads(line)["listening"])
        return p, url

    def get(self, url, path, token="cli-token"):
        conn = http.client.HTTPConnection(url.hostname, url.port, timeout=10)
        try:
            conn.request("GET", path, headers={"Authorization": f"Bearer {token}"} if token else {})
            r = conn.getresponse()
            return r.status, json.loads(r.read())
        finally:
            conn.close()

    def test_it_prints_where_it_listens_on_loopback(self):
        _, url = self.start()
        self.assertEqual(url.scheme, "http")
        self.assertEqual(url.hostname, "127.0.0.1")
        self.assertGreater(url.port, 0)
        name = os.path.basename(self.dir)
        status, payload = self.get(url, f"/v1/brains/{name}")
        self.assertEqual((status, payload["brain"], payload["open_episodes"]), (200, name, 1))

    def test_name_overrides_the_directory_name(self):
        _, url = self.start("--name", "cafe")
        self.assertEqual(self.get(url, "/v1/brains/cafe")[0], 200)
        self.assertEqual(self.get(url, f"/v1/brains/{os.path.basename(self.dir)}")[0], 404)

    def test_the_token_never_comes_from_the_command_line(self):
        run = subprocess.run([sys.executable, "-m", "neurons.server", "--brain", self.dir, "--port", "0",
                              "--token", "x"], env=self.env(), capture_output=True, text=True, timeout=20)
        self.assertNotEqual(run.returncode, 0)

    def test_a_non_ascii_token_is_refused_at_start(self):
        run = subprocess.run([sys.executable, "-m", "neurons.server", "--brain", self.dir, "--port", "0"],
                             env=self.env("caf\u00e9"), capture_output=True, text=True, timeout=20)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("NEURONS_BRAIN_TOKEN", run.stderr)

    def test_a_negative_lock_timeout_is_refused_at_start(self):
        run = subprocess.run([sys.executable, "-m", "neurons.server", "--brain", self.dir, "--port", "0",
                              "--lock-timeout", "-5"], env=self.env(), capture_output=True, text=True, timeout=20)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("--lock-timeout", run.stderr)

    def test_a_taken_port_exits_non_zero(self):
        _, url = self.start()
        run = subprocess.run([sys.executable, "-m", "neurons.server", "--brain", self.dir, "--port", str(url.port)],
                             env=self.env(), capture_output=True, text=True, timeout=20)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("Address already in use", run.stderr)

    def test_without_the_environment_variable_every_route_is_forbidden(self):
        p, url = self.start(token=None)
        # Health is token-optional: returns 200 even with no configured token.
        status, payload = self.get(url, "/v1/health", token="anything")
        self.assertEqual(status, 200)
        # All other routes are still forbidden.
        name = os.path.basename(self.dir)
        status2, payload2 = self.get(url, f"/v1/brains/{name}", token="anything")
        self.assertEqual((status2, payload2["code"]), (403, "forbidden"))
        self.assertIn("NEURONS_BRAIN_TOKEN", p.stderr.readline())

    def test_the_token_never_reaches_the_output(self):
        p, url = self.start(token="very-secret-cli-token")
        self.get(url, "/v1/health", token="very-secret-cli-token")
        self.get(url, "/v1/health", token="a-wrong-token")
        p.send_signal(signal.SIGTERM)
        out, err = p.communicate(timeout=10)
        self.assertNotIn("very-secret-cli-token", out + err)
        self.assertNotIn("a-wrong-token", out + err)
        self.assertEqual(len([l for l in err.splitlines() if l.startswith("{")]), 2, err)

    def test_sigterm_finishes_a_write_in_flight_and_the_write_survives(self):
        p, url = self.start()
        name = os.path.basename(self.dir)
        body = json.dumps({"kind": "visit", "context": {"table": "9"}}).encode()
        sock = socket.create_connection((url.hostname, url.port), timeout=10)
        try:
            head = (f"POST /v1/brains/{name}/episodes HTTP/1.1\r\nHost: x\r\nAuthorization: Bearer cli-token\r\n"
                    f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n").encode()
            sock.sendall(head + body[:5])
            # Let the server accept the connection (it does at once) and its handler start waiting for the rest.
            time.sleep(1.0)
            p.send_signal(signal.SIGTERM)
            time.sleep(0.3)
            self.assertIsNone(p.poll(), "the server exited with a request in flight")
            sock.sendall(body[5:])
            reply = b""
            while chunk := sock.recv(65536):
                reply += chunk
        finally:
            sock.close()
        status_line, _, payload = reply.partition(b"\r\n\r\n")
        self.assertIn(b" 201 ", status_line.split(b"\r\n")[0], reply)
        ep = json.loads(payload)["id"]
        self.assertEqual(p.wait(10), 0, p.stderr.read())
        g = open_brain(self.dir, durable=False)
        try:
            self.assertEqual(EpisodeBrain(g).episode(ep)["props"], {"table": "9"})
        finally:
            g.log.close()

    def test_an_idle_connection_doesnt_hold_up_sigterm(self):
        p, url = self.start("--request-timeout", "2")
        idle = socket.create_connection((url.hostname, url.port), timeout=10)
        try:
            time.sleep(0.3)
            p.send_signal(signal.SIGTERM)
            self.assertEqual(p.wait(10), 0, p.stderr.read())
        finally:
            idle.close()

    def test_a_client_that_stops_mid_body_gets_408_after_the_request_timeout(self):
        p, url = self.start("--request-timeout", "1")
        sock = socket.create_connection((url.hostname, url.port), timeout=10)
        try:
            sock.sendall(f"POST /v1/brains/{os.path.basename(self.dir)}/episodes HTTP/1.1\r\nHost: x\r\n"
                         f"Authorization: Bearer cli-token\r\nContent-Length: 100\r\n\r\n{{\"kind\"".encode())
            reply = b""
            while chunk := sock.recv(65536):  # headers and body may arrive in separate reads: read to the close
                reply += chunk
        finally:
            sock.close()
        self.assertIn(b" 408 ", reply.split(b"\r\n")[0], reply)
        self.assertIn(b'"timeout"', reply)

    def test_sigterm_exits_zero_and_a_restart_sees_every_episode(self):
        p, url = self.start()
        self.assertEqual(self.get(url, "/v1/health")[0], 200)
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(10), 0, p.stderr.read())
        g = open_brain(self.dir, durable=False)
        try:
            self.assertEqual(EpisodeBrain(g).episode(self.episode)["props"], {"table": "4"})
        finally:
            g.log.close()
        _, url2 = self.start()
        self.assertEqual(self.get(url2, f"/v1/brains/{os.path.basename(self.dir)}")[1]["open_episodes"], 1)


if __name__ == "__main__":
    unittest.main()
