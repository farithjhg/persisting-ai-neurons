import json
import threading
import unittest
import urllib.error
import urllib.request

from examples.waiter_brain.server import serve

from helpers import memory_waiter


class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = serve(memory_waiter(), port=0)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, method, path, body=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read())

    def test_visit_over_http(self):
        code, r = self.call("POST", "/visits", {"table": "12"})
        self.assertEqual(code, 201)
        vid = r["visit_id"]
        code, r = self.call("POST", f"/visits/{vid}/messages", {"text": "Two Estrellas please"})
        self.assertEqual((code, r["stage"]), (200, "STARTERS"))
        code, r = self.call("GET", f"/visits/{vid}")
        self.assertEqual(r["bill"]["total"], 8.0)
        self.assertEqual(r["table"], "12")
        self.assertIn(vid, self.call("GET", "/visits")[1]["open"])
        self.call("POST", f"/visits/{vid}/messages", {"text": "Card"})
        code, r = self.call("POST", f"/visits/{vid}/messages", {"text": "Another beer"})
        self.assertEqual(code, 409)
        code, r = self.call("GET", "/brain")
        self.assertEqual(code, 200)
        self.assertIn("fact", r["stats"])

    def test_errors(self):
        self.assertEqual(self.call("POST", "/visits/visit:9999/messages", {"text": "hi"})[0], 404)
        self.assertEqual(self.call("GET", "/visits/visit:9999")[0], 404)
        self.assertEqual(self.call("POST", "/visits", raw=b"{not json")[0], 400)
        vid = self.call("POST", "/visits", {"table": 1})[1]["visit_id"]
        self.assertEqual(self.call("POST", f"/visits/{vid}/messages", {"text": ""})[0], 400)
        self.assertEqual(self.call("GET", "/nope")[0], 404)


if __name__ == "__main__":
    unittest.main()
