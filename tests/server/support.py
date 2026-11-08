"""A brain behind the HTTP wrapper for the server tests: a café declared with the library, a server on a free port in
a background thread, and a small client that returns (status, JSON payload, headers).

Nothing here imports the waiter. The café is the one in neurons/README.md: a dairy allergen reached through milk,
three drinks, a carrot cake, and the signals that teach pairings.
"""

import http.client
import json
import shutil
import tempfile
import threading

from neurons import FACT, declare_constraint, declare_signal, open_brain
from neurons.server import make_server

TOKEN = "test-brain-token-7c1e"
ADMIN = "test-admin-token-3b7d"
NAME = "cafe"
A = f"/v1/brains/{NAME}/admin"
DRINKS = [{"item": "drink:flat_white", "prior": 1.0}, {"item": "drink:espresso", "prior": 0.7},
          {"item": "drink:oat_latte", "prior": 0.6}]


def seed(g):
    for id, type in (("cafe:main", "cafe"), ("cake:carrot", "cake"), ("drink:flat_white", "drink"),
                     ("drink:espresso", "drink"), ("drink:oat_latte", "drink"), ("ingredient:milk", "ingredient"),
                     ("allergen:dairy", "allergen")):
        g.add_node(id, type, FACT)
    g.add_edge("drink:flat_white", "contains", "ingredient:milk", FACT)
    g.add_edge("ingredient:milk", "has_allergen", "allergen:dairy", FACT)
    g.protected_types = frozenset({"allergen"})
    g.protected_relations = frozenset({"has_allergen"})
    declare_constraint(g, "constraint:allergens", paths=[["contains", "has_allergen"]], record="declares_allergy")
    declare_signal(g, "signal:pairs", on="accepted", relation="pairs_with", delta=0.5)
    declare_signal(g, "signal:declined", on="rejected", relation="pairs_with", delta=-0.3)
    declare_signal(g, "signal:ordered", on="committed", relation="popular", delta=0.1, src="cafe:main")
    return g


class Running:
    """A seeded brain in a temporary directory, served on 127.0.0.1 until ``close``. ``seeded=False`` gives an empty
    brain, for the admin tests that declare the café over HTTP. ``durable=True`` fsyncs every write, as a deployed brain
    does."""

    def __init__(self, token=TOKEN, name=NAME, lock_timeout=2.0, admin_token=ADMIN, seeded=True, durable=False):
        self.dir = tempfile.mkdtemp(prefix="neurons-server-")
        self.graph = open_brain(self.dir, durable=durable)
        if seeded:
            seed(self.graph)
        self.server = make_server(self.graph, token, name, host="127.0.0.1", port=0, lock_timeout=lock_timeout,
                                  admin_token=admin_token)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def call(self, method, path, body=None, token=TOKEN, headers=None, raw=None):
        host, port = self.server.server_address[:2]
        conn = http.client.HTTPConnection(host, port, timeout=10)
        h = dict(headers or {})
        if token is not None:
            h["Authorization"] = f"Bearer {token}"
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        if data is not None:
            h.setdefault("Content-Type", "application/json")
        try:
            conn.request(method, path, body=data, headers=h)
            r = conn.getresponse()
            text = r.read().decode()
            return r.status, (json.loads(text) if text else None), {k.lower(): v for k, v in r.getheaders()}
        finally:
            conn.close()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.graph.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)
