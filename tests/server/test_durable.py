"""The HTTP server on a durable brain (every write fsync'd, as deployed): writes made over HTTP survive a restart, and
while the server holds the brain no other process can open it."""

import os
import subprocess
import sys
import unittest
import urllib.parse

from neurons import FACT, open_brain

from server.support import A, ADMIN, Running

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OPENER = r"""
import sys
sys.path.insert(0, sys.argv[1])
import neurons
locked = getattr(neurons, "BrainLockedError", ())  # absent before the lock existed: the open then succeeds
try:
    neurons.open_brain(sys.argv[2])
except locked as error:
    print("locked:", error)
else:
    print("opened")
"""


def q(s):
    return urllib.parse.quote(s, safe="")


class DurableServerTest(unittest.TestCase):
    def setUp(self):
        self.srv = Running(seeded=False, durable=True)

    def tearDown(self):
        self.srv.close()

    def test_writes_over_http_survive_a_restart(self):
        self.assertTrue(self.srv.graph.log.durable)
        for id, price in (("drink:tea", 2.5), ("drink:mocha", 3.9)):
            s, p, _ = self.srv.call("PUT", f"{A}/facts/{q(id)}", {"type": "drink", "props": {"price": price}},
                                    token=ADMIN)
            self.assertEqual(s, 201, p)
        s, p, _ = self.srv.call("DELETE", f"{A}/facts/{q('drink:mocha')}", token=ADMIN)
        self.assertIn(s, (200, 204), p)

        self.srv.server.shutdown()
        self.srv.server.server_close()
        self.srv.graph.log.close()
        g = open_brain(self.srv.dir, durable=True)
        self.srv.graph = g  # closed again by tearDown
        tea = g.node("drink:tea")
        self.assertEqual((tea.type, tea.layer, tea.props), ("drink", FACT, {"price": 2.5}))
        self.assertNotIn("drink:mocha", g.nodes)

    def test_another_process_cannot_open_the_served_brain(self):
        result = subprocess.run([sys.executable, "-c", OPENER, ROOT, self.srv.dir], capture_output=True, text=True,
                                timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.startswith("locked:"), result.stdout + result.stderr)
        self.assertIn(os.path.normcase(self.srv.dir), os.path.normcase(result.stdout), "the error names the directory")


if __name__ == "__main__":
    unittest.main()
