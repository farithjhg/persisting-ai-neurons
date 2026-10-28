"""Each episode route calls the library operation it names and returns its result as JSON."""

import json
import unittest

from neurons import EpisodeBrain

from server.support import DRINKS, NAME, Running

B = f"/v1/brains/{NAME}"


class RouteTest(unittest.TestCase):
    def setUp(self):
        self.srv = Running()
        self.lib = EpisodeBrain(self.srv.graph)

    def tearDown(self):
        self.srv.close()

    def ok(self, method, path, body=None, status=200, **kw):
        s, p, _ = self.srv.call(method, path, body=body, **kw)
        self.assertEqual(s, status, p)
        return p

    def open(self, **body):
        return self.ok("POST", f"{B}/episodes", {"kind": "visit", **body}, status=201)

    def test_open_returns_the_new_episode_as_the_library_reads_it(self):
        ep = self.open(context={"table": "4", "guests": 2}, subject="guest:ana")
        self.assertEqual(ep, self.lib.episode(ep["id"]))
        self.assertEqual((ep["kind"], ep["status"], ep["props"], ep["subject"]),
                         ("visit", "open", {"table": "4", "guests": 2}, "guest:ana"))
        self.assertEqual(self.open()["id"], "visit:0002")

    def test_open_masks_the_context_as_the_library_does(self):
        ep = self.open(context={"note": "call me on 612 345 678"})
        self.assertNotIn("612 345 678", json.dumps(ep))

    def test_a_visit_end_to_end(self):
        ep = self.open(context={"table": "4"})["id"]
        E = f"{B}/episodes/{ep}"
        r = self.ok("POST", f"{E}/record", {"kind": "declares_allergy", "data": {"text": "no dairy"},
                                            "mentions": ["allergen:dairy"]})
        self.assertEqual(r, {"record": f"{ep}:r001", "conflicts": []})
        s = self.ok("POST", f"{E}/suggest", {"need": "drink", "candidates": DRINKS, "for": "cake:carrot"})
        self.assertEqual(s["winner"]["item"], "drink:espresso")
        self.assertEqual(s["vetoed"][0]["item"], "drink:flat_white")
        self.assertIn("on_fail", s["vetoed"][0])
        self.assertIn("constraint:allergens", s["vetoed"][0]["reason"])
        self.assertEqual([x["item"] for x in s["ranked"]], ["drink:espresso", "drink:oat_latte"])
        self.ok("POST", f"{E}/record", {"kind": "declined"})
        s2 = self.ok("POST", f"{E}/suggest", {"need": "drink", "candidates": DRINKS, "for": "cake:carrot"})
        self.assertEqual(s2["winner"]["item"], "drink:oat_latte")
        c = self.ok("POST", f"{E}/commit", {"item": "drink:oat_latte", "qty": 2})
        self.assertEqual((c["commitment"]["item"], c["commitment"]["qty"]), ("drink:oat_latte", 2))
        closed = self.ok("POST", f"{E}/close", {"outcome": "paid"})
        self.assertEqual(closed["episode"], ep)
        taught = {(x["src"], x["relation"], x["dst"], x["delta"]) for x in closed["learned"]}
        self.assertEqual(taught, {("cake:carrot", "pairs_with", "drink:oat_latte", 0.5),
                                  ("cake:carrot", "pairs_with", "drink:espresso", -0.3),
                                  ("cafe:main", "popular", "drink:oat_latte", 0.1)})
        self.assertEqual(self.ok("GET", E)["status"], "closed")
        # What the visit taught shows in the next one.
        nxt = self.open()["id"]
        s3 = self.ok("POST", f"{B}/episodes/{nxt}/suggest",
                     {"need": "drink", "candidates": DRINKS, "for": "cake:carrot"})
        self.assertEqual(s3["winner"]["item"], "drink:oat_latte")

    def test_suggest_without_for_and_without_priors(self):
        ep = self.open()["id"]
        s = self.ok("POST", f"{B}/episodes/{ep}/suggest", {"need": "drink", "candidates": [{"item": "drink:espresso"}]})
        self.assertEqual((s["winner"]["item"], s["winner"]["prior"]), ("drink:espresso", 0.0))
        empty = self.ok("POST", f"{B}/episodes/{ep}/suggest", {"need": "drink", "candidates": []})
        self.assertEqual((empty["winner"], empty["suggestion"]), (None, None))

    def test_a_recorded_allergy_reports_the_conflicting_commitment_as_an_object(self):
        ep = self.open()["id"]
        E = f"{B}/episodes/{ep}"
        cid = self.ok("POST", f"{E}/commit", {"item": "drink:flat_white"})["commitment"]["id"]
        r = self.ok("POST", f"{E}/record", {"kind": "declares_allergy", "mentions": ["allergen:dairy"]})
        self.assertEqual(len(r["conflicts"]), 1)
        conflict = r["conflicts"][0]
        self.assertIsInstance(conflict, dict)
        self.assertEqual((conflict["commitment"], conflict["item"]), (cid, "drink:flat_white"))
        self.assertIn("constraint:allergens", conflict["reason"])

    def test_settle_withdraw_and_read(self):
        ep = self.open()["id"]
        E = f"{B}/episodes/{ep}"
        sid = self.ok("POST", f"{E}/suggest", {"need": "drink", "candidates": DRINKS})["suggestion"]
        self.assertEqual(self.ok("POST", f"{E}/suggestions/{sid}", {"outcome": "lapsed"}),
                         {"suggestion": sid, "outcome": "lapsed"})
        cid = self.ok("POST", f"{E}/commit", {"item": "drink:espresso"})["commitment"]["id"]
        view = self.ok("POST", f"{E}/commitments/{cid}/withdraw", {})
        self.assertEqual(view, self.lib.episode(ep))
        self.assertEqual([c["status"] for c in view["commitments"]], ["withdrawn"])
        self.assertEqual(self.ok("POST", f"{E}/commitments/{cid}/withdraw"), view)  # no body, and again: a no-op
        self.assertEqual(self.ok("GET", E), self.lib.episode(ep))

    def test_ids_with_a_colon_work_encoded_or_not(self):
        ep = self.open()["id"]
        self.assertEqual(self.ok("GET", f"{B}/episodes/{ep.replace(':', '%3A')}")["id"], ep)

    def test_list_filters_by_status_kind_and_context(self):
        a = self.open(context={"table": "4"})["id"]
        b = self.ok("POST", f"{B}/episodes", {"kind": "order", "context": {"table": "4"}}, status=201)["id"]
        c = self.open(context={"table": "7"})["id"]
        self.ok("POST", f"{B}/episodes/{c}/close", {"outcome": "left"})
        ids = lambda q: [e["id"] for e in self.ok("GET", f"{B}/episodes{q}")["episodes"]]
        self.assertEqual(ids(""), [a, b, c])
        self.assertEqual(ids("?status=open"), [a, b])
        self.assertEqual(ids("?status=closed"), [c])
        self.assertEqual(ids("?kind=visit"), [a, c])
        self.assertEqual(ids("?props.table=4&kind=visit"), [a])
        self.assertEqual(ids("?props.table=9"), [])
        self.assertEqual(self.ok("GET", f"{B}/episodes?status=open")["episodes"], self.lib.episodes(status="open"))

    def test_log_lines_name_the_episode_and_the_operation(self):
        ep = self.open()["id"]
        with self.assertLogs("neurons.server", "INFO") as logs:
            self.ok("POST", f"{B}/episodes/{ep}/record", {"kind": "said", "data": {"text": "a secret wish"}})
            self.ok("GET", f"{B}/episodes/{ep}")
            self.ok("GET", f"{B}/episodes")
        lines = [json.loads(r.getMessage()) for r in logs.records]
        self.assertEqual([(l["op"], l["episode"], l["status"]) for l in lines],
                         [("record", ep, 200), ("read", ep, 200), ("list", None, 200)])
        self.assertNotIn("a secret wish", "".join(logs.output))


if __name__ == "__main__":
    unittest.main()
