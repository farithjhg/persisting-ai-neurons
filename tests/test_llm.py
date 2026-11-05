import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

from examples.waiter_brain import Graph, Waiter
from examples.waiter_brain.llm import FALLBACK_BETA, MODEL, LLMUnderstander, build_schema

try:
    import anthropic
except ImportError:  # the SDK is only needed for the LLM layer
    anthropic = None


def result(intent, items=(), allergens=(), kind="none", category="none", no_allergies=False, sentiment="none"):
    return {"intent": intent, "items": [{"item": i, "qty": q} for i, q in items],
            "allergens": list(allergens), "kind": kind, "category": category, "no_allergies": no_allergies,
            "sentiment": sentiment}


def message(payload, stop_reason="end_turn"):
    text = payload if isinstance(payload, str) else json.dumps(payload)
    return SimpleNamespace(stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)])


class FakeClient:
    """Stands in for anthropic.Anthropic(): answers from a function of the customer's text."""

    def __init__(self, answer):
        self.answer = answer
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **request):
        self.requests.append(request)
        said = request["messages"][-1]["content"].rsplit("Customer's new message: ", 1)[1]
        out = self.answer(said)
        if isinstance(out, Exception):
            raise out
        return out


def llm_waiter(answer):
    g = Graph()
    w = Waiter(g)  # seeds the graph first
    client = FakeClient(answer)
    w.nlu = LLMUnderstander(g, client=client)
    return w, client


class RequestShapeTest(unittest.TestCase):
    def test_request_follows_the_api_contract(self):
        w, client = llm_waiter(lambda said: message(result("no_allergies", no_allergies=True)))
        vid = w.open_visit(1).visit_id
        w.handle(vid, "None of us, thanks")
        req = client.requests[0]
        self.assertEqual(req["model"], MODEL)
        self.assertEqual(req["betas"], [FALLBACK_BETA])
        self.assertEqual(req["fallbacks"], "default")
        self.assertEqual(req["output_config"]["effort"], "low")
        self.assertEqual(req["output_config"]["format"]["type"], "json_schema")
        self.assertNotIn("tool_choice", req)  # forced tool use is rejected by this model
        self.assertNotIn("thinking", req)     # thinking can't be disabled; effort controls it
        self.assertEqual(req["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertIn("item:ribeye-steak", req["system"][0]["text"])
        ctx = req["messages"][0]["content"]
        self.assertIn("Service stage: ALLERGIES", ctx)
        self.assertIn("open question: does anyone at the table have food allergies", ctx)

    def test_schema_only_allows_ids_that_exist_in_the_graph(self):
        g = Waiter(Graph()).g
        schema = build_schema(g)
        item_enum = schema["properties"]["items"]["items"]["properties"]["item"]["enum"]
        self.assertIn("item:ribeye-steak", item_enum)
        self.assertEqual(len(item_enum), len([n for n in g.find(type="item")]))
        self.assertEqual(set(schema["properties"]["allergens"]["items"]["enum"]),
                         {n.id for n in g.find(type="allergen")})
        self.assertFalse(schema["additionalProperties"])

    def test_context_carries_pending_suggestion_and_history(self):
        answers = {"No allergies": result("no_allergies", no_allergies=True),
                   "The ribeye please": result("order", [("item:ribeye-steak", 1)]),
                   "Go on then": result("accept")}
        w, client = llm_waiter(lambda said: message(answers[said]))
        vid = w.open_visit(1).visit_id
        for text in answers:
            w.handle(vid, text)
        ctx = client.requests[-1]["messages"][0]["content"]
        self.assertIn("Waiter's pending suggestion: Malbec (glass) (with the Ribeye Steak)", ctx)
        self.assertIn("customer: The ribeye please", ctx)


class UnderstandingTest(unittest.TestCase):
    def test_llm_understands_what_the_rules_cannot(self):
        answers = {"Nobody here is allergic to anything": result("no_allergies", no_allergies=True),
                   "Could we get a couple of those Spanish lagers?": result("order", [("item:estrella", 2)])}
        w, _ = llm_waiter(lambda said: message(answers[said]))
        vid = w.open_visit(1).visit_id
        w.handle(vid, "Nobody here is allergic to anything")
        r = w.handle(vid, "Could we get a couple of those Spanish lagers?")
        self.assertEqual(r.intent, "order")
        self.assertEqual(w.bill(vid)["lines"][0], {"item": "item:estrella", "name": "Estrella Lager",
                                                   "qty": 2, "unit_price": 4.0, "subtotal": 8.0})
        self.assertEqual(w.understanding_stats(), {"llm": 2})

    def test_api_failure_falls_back_to_rules(self):
        w, _ = llm_waiter(lambda said: ConnectionError("network down"))
        vid = w.open_visit(1).visit_id
        r = w.handle(vid, "No allergies, two Estrellas please")
        self.assertEqual(r.intent, "order")
        self.assertEqual(w.bill(vid)["total"], 8.0)
        self.assertEqual(w.understanding_stats(), {"fallback": 1})

    def test_unusable_responses_fall_back_to_rules(self):
        bad = [message("not json"),
               message(result("order", [("item:unicorn-steak", 1)])),    # invented dish
               message(result("order", allergens=["allergen:kryptonite"])),
               message(result("dance")),                                  # invented intent
               message(result("order", [("item:cola", 1)]), stop_reason="refusal"),
               message(result("order", [("item:cola", 1)]), stop_reason="max_tokens")]
        for response in bad:
            with self.subTest(response=response.content[0].text, stop=response.stop_reason):
                w, _ = llm_waiter(lambda said, r=response: r)
                vid = w.open_visit(1).visit_id
                r = w.handle(vid, "A cola please")
                self.assertEqual(r.intent, "order")
                self.assertEqual(w.understanding_stats(), {"fallback": 1})

    def test_absurd_quantity_is_clamped(self):
        w, _ = llm_waiter(lambda said: message(result("order", [("item:cola", 500)])))
        vid = w.open_visit(1).visit_id
        w.handle(vid, "Colas for everyone")
        self.assertEqual(w.bill(vid)["lines"][0]["qty"], 1)


class AllergySafetyNetTest(unittest.TestCase):
    def test_allergy_the_llm_missed_is_still_declared(self):
        text = "We'll have the pear salad, my son is allergic to nuts"
        w, _ = llm_waiter(lambda said: message(result("order", [("item:pear-walnut-salad", 1)])))
        vid = w.open_visit(1).visit_id
        r = w.handle(vid, text)
        self.assertIn("flagged a nut allergy", r.text)
        self.assertIn("can't serve it", r.text)
        self.assertEqual(w.bill(vid)["lines"], [])

    def test_allergy_beats_a_contradictory_no_allergies(self):
        w, _ = llm_waiter(lambda said: message(result("no_allergies", no_allergies=True)))
        vid = w.open_visit(1).visit_id
        w.handle(vid, "No, well actually I'm allergic to nuts")
        self.assertEqual(w.g.node(vid).props["allergy_check"], "declared")
        self.assertEqual([e.dst for e in w.g.out(vid, "declares_allergy")], ["allergen:nuts"])


@unittest.skipIf(anthropic is None, "anthropic SDK not installed")
class RealSDKTest(unittest.TestCase):
    """Drives the real SDK against a local stand-in for the API, to check what goes over the wire."""

    def setUp(self):
        self.seen = []
        seen = self.seen
        body = {"id": "msg_test", "type": "message", "role": "assistant", "model": MODEL,
                "content": [{"type": "text", "text": json.dumps(result("order", [("item:rioja", 1)]))}],
                "stop_reason": "end_turn", "stop_sequence": None,
                "usage": {"input_tokens": 10, "output_tokens": 5}}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers["Content-Length"])
                seen.append((self.path, dict(self.headers), json.loads(self.rfile.read(length))))
                data = json.dumps(body).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def test_wire_format(self):
        client = anthropic.Anthropic(api_key="test-key", base_url=f"http://127.0.0.1:{self.server.server_address[1]}",
                                     max_retries=0)
        w = Waiter(Graph())
        w.nlu = LLMUnderstander(w.g, client=client)
        vid = w.open_visit(1).visit_id
        r = w.handle(vid, "I'll take a glass of the Rioja")
        self.assertEqual((r.intent, w.understanding_stats()), ("order", {"llm": 1}))
        path, headers, sent = self.seen[0]
        self.assertTrue(path.startswith("/v1/messages"))
        self.assertIn(FALLBACK_BETA, headers.get("anthropic-beta", ""))
        self.assertEqual(sent["model"], MODEL)
        self.assertEqual(sent["fallbacks"], "default")
        self.assertEqual(sent["output_config"]["format"]["type"], "json_schema")
        self.assertNotIn("betas", sent)  # the SDK turns betas into the header


if __name__ == "__main__":
    unittest.main()
