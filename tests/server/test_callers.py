"""Named callers: each with its own token, stored as a hash; the log names the caller; one entry is revoked alone."""

import hashlib
import http.client
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

from neurons import open_brain
from neurons.server import Callers, make_server

from server.support import ADMIN, NAME, TOKEN, seed

ROOT = Path(__file__).resolve().parents[2]
ALICE, BOB, CONNECTOR = "alice-token-5d1c9e", "bob-token-8a2f71", "connector-caller-token-44e0"
digest = lambda token: hashlib.sha256(token.encode()).hexdigest()


class CallersTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="neurons-callers-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.file = os.path.join(self.dir, "callers.json")
        self.write({"alice": {"role": "brain", "sha256": digest(ALICE)},
                    "bob": {"role": "brain", "sha256": digest(BOB)},
                    "ingest": {"role": "connector", "sha256": digest(CONNECTOR)}})
        self.graph = seed(open_brain(os.path.join(self.dir, "brain"), durable=False))
        self.addCleanup(self.graph.log.close)
        self.server = make_server(self.graph, TOKEN, NAME, admin_token=ADMIN, callers=self.file)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.lines = []
        handler = logging.Handler()
        handler.emit = lambda record: self.lines.append(json.loads(record.getMessage()))
        logger = logging.getLogger("neurons.server")
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        self.addCleanup(logger.removeHandler, handler)

    def write(self, callers):
        Path(self.file).write_text(json.dumps({"callers": callers}))
        os.utime(self.file, ns=(time.time_ns(), time.time_ns()))

    def get(self, token, path=f"/v1/brains/{NAME}"):
        conn = http.client.HTTPConnection(*self.server.server_address[:2], timeout=10)
        try:
            conn.request("GET", path, headers={"Authorization": f"Bearer {token}"})
            response = conn.getresponse()
            response.read()
            return response.status
        finally:
            conn.close()

    def test_each_caller_is_named_in_the_log_and_the_shared_token_still_works(self):
        self.assertEqual([self.get(ALICE), self.get(BOB), self.get(TOKEN)], [200, 200, 200])
        self.assertEqual([line.get("caller") for line in self.lines], ["caller:alice", "caller:bob", "brain"])
        self.assertNotIn(ALICE, json.dumps(self.lines))

    def test_a_caller_opens_only_its_role(self):
        self.assertEqual(self.get(CONNECTOR), 401, "a connector caller is not a brain caller")
        self.assertEqual(self.get(ALICE, f"/v1/brains/{NAME}/admin/facts"), 401, "nor an admin")

    def test_removing_an_entry_revokes_that_caller_alone(self):
        self.assertEqual(self.get(BOB), 200)
        self.write({"alice": {"role": "brain", "sha256": digest(ALICE)}})
        self.assertEqual((self.get(BOB), self.get(ALICE)), (401, 200))

    def test_a_bad_edit_keeps_the_callers_last_read(self):
        Path(self.file).write_text("{not json")
        os.utime(self.file, ns=(time.time_ns() + 10**9, time.time_ns() + 10**9))
        self.assertEqual(self.get(ALICE), 200)

    def test_bad_files_and_a_shared_token_reused_are_refused_at_start(self):
        for bad in ({"callers": {"a b": {"role": "brain", "sha256": digest("x")}}},
                    {"callers": {"a": {"role": "admin", "sha256": digest("x")}}},
                    {"callers": {"a": {"role": "brain", "sha256": "short"}}}, {"nope": 1}):
            Path(self.file).write_text(json.dumps(bad))
            with self.assertRaises(ValueError):
                Callers(self.file)
        self.write({"a": {"role": "brain", "sha256": digest(TOKEN)}})
        with self.assertRaises(ValueError):
            make_server(self.graph, TOKEN, NAME, callers=self.file)

    def test_callers_alone_open_the_api_without_a_shared_token(self):
        server = make_server(self.graph, None, NAME, callers=self.file)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            conn = http.client.HTTPConnection(*server.server_address[:2], timeout=10)
            conn.request("GET", f"/v1/brains/{NAME}", headers={"Authorization": f"Bearer {ALICE}"})
            self.assertEqual(conn.getresponse().status, 200)
            conn.close()
        finally:
            server.shutdown()
            server.server_close()

    def test_token_hash(self):
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        out = subprocess.run([sys.executable, "-m", "neurons.maintain", "token-hash"], input=ALICE + "\n",
                             capture_output=True, text=True, cwd=ROOT, env=env, timeout=30)
        self.assertEqual(out.stdout.strip(), digest(ALICE))


if __name__ == "__main__":
    unittest.main()
