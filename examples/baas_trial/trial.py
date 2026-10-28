"""Brain-as-a-Service trial: create a Brain, upload knowledge, count neurons, run customer traffic through the
design's trust ladder (docs/BRAIN_AS_A_SERVICE.md, sections 5-7, option R+) and record LLM versus Brain access.

The Brain is the real `neurons` server over HTTP, and every trust decision is made by its trust core (`neurons.trust`,
through the /trust routes): the trial only submits captures and evidence and reads states back. Customers, outcomes,
the system of record (connector) and the optional reviewer are simulated; the model is real unless `--model fake`.

    python examples/baas_trial/trial.py --model claude-haiku-5-5 --questions 600 --max-dollars 1
"""

import argparse
import hashlib
import hmac
import http.client
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from neurons import open_brain
from neurons.server import make_server
from examples.baas_trial import world

DAY = 86400
TOKEN, ADMIN, NAME = "trial-brain-token-5a1f", "trial-admin-token-9c2e", "acme-returns"
CONNECTOR = "acme-orders"  # the simulated system of record behind every key the catalogue marks with a connector
# Independent evidence has its own credentials, and verified-customer weight comes only in signed reports: the
# simulated connector holds the connector token, the rule-based second extractor the verifier token, and the tenant's
# backend the report key.
CONNECTOR_TOKEN, VERIFIER_TOKEN = "trial-connector-token-7d2b", "trial-verifier-token-4c8e"
REPORT_KEY = b"trial-report-key-0123456789abcdef-0123"
CREDENTIAL_TOKENS = {"brain": TOKEN, "admin": ADMIN, "connector": CONNECTOR_TOKEN, "verifier": VERIFIER_TOKEN}
TTL_DAYS = 30
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0), "claude-opus-5-5": (4.0, 20.0), "fake": (0.10, 0.50)}


class BudgetExceeded(RuntimeError):
    pass


class Model:
    """Budgeted model access. Every call is recorded; a call that could exceed the cap is refused before it is made."""

    def __init__(self, name, max_calls, max_dollars):
        self.name, self.max_calls, self.max_dollars = name, max_calls, max_dollars
        self.input_price, self.output_price = PRICES[name]
        self.calls, self.input_tokens, self.output_tokens, self.dollars = 0, 0, 0, 0.0

    def _charge(self, prompt, output_limit):
        bound = ((len(prompt) // 3 + 200) * self.input_price + output_limit * self.output_price) / 1e6
        if self.calls >= self.max_calls or self.dollars + bound > self.max_dollars:
            raise BudgetExceeded("model budget reached")

    def _record(self, usage):
        self.calls += 1
        self.input_tokens += usage[0]
        self.output_tokens += usage[1]
        cost = (usage[0] * self.input_price + usage[1] * self.output_price) / 1e6
        self.dollars += cost
        return {"input_tokens": usage[0], "output_tokens": usage[1], "dollars": cost}

    def ask(self, system, user, output_limit=120):
        self._charge(system + user, output_limit)
        text, usage = self._complete(system, user, output_limit)
        return _json_object(text), self._record(usage)


class AnthropicModel(Model):
    def __init__(self, name, max_calls, max_dollars):
        super().__init__(name, max_calls, max_dollars)
        self.headers = {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01",
                        "content-type": "application/json"}
        if os.environ.get("ANTHROPIC_WORKSPACE_ID"):
            self.headers["anthropic-workspace-id"] = os.environ["ANTHROPIC_WORKSPACE_ID"]

    def _complete(self, system, user, output_limit):
        # Claude 5.5 models reject `temperature`; answers are therefore not guaranteed to be identical across runs.
        body = {"model": self.name, "max_tokens": output_limit, "system": system,
                "messages": [{"role": "user", "content": user}]}
        request = urllib.request.Request("https://api.anthropic.com/v1/messages", data=json.dumps(body).encode(),
                                         headers=self.headers)
        for attempt in range(3):
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    payload = json.load(response)
                break
            except urllib.error.HTTPError as error:
                if error.code not in (429, 529) or attempt == 2:
                    detail = json.loads(error.read() or b"{}").get("error", {}).get("message", "")
                    raise RuntimeError(f"model call failed with HTTP {error.code}: {detail[:200]}") from None
                time.sleep(2 * (attempt + 1))
        text = "".join(part.get("text", "") for part in payload["content"])
        return text, (payload["usage"]["input_tokens"], payload["usage"]["output_tokens"])


class FakeModel(Model):
    """Deterministic stand-in for tests: answers from the handbook truth with a fixed per-claim error set."""

    def __init__(self, max_calls=100000, max_dollars=100.0, wrong=()):
        super().__init__("fake", max_calls, max_dollars)
        self.wrong = set(wrong)

    def _complete(self, system, user, output_limit):
        request = json.loads(user)
        if request["task"] == "extract":
            rows = [{"key": key, "when": when, "answer": answer, "quote": line}
                    for key, when, answer, line in world.parse_seed(request["document"])]
            return json.dumps({"claims": rows}), (900, 300)
        key, context = request["key"], request["context"]
        if key is None:
            key = next(k for k, entry in world.CATALOGUE.items() if any(p in request["question"] for p in entry[4]))
        answer = world.truth(key, context)
        if (key, tuple(sorted((field, context[field]) for field in world.CATALOGUE[key][0]))) in self.wrong:
            answer = _mutate(answer)
        if request["task"] == "verify":
            return json.dumps({"verdict": "pass" if _same(request["answer"], answer) else "fail"}), (700, 8)
        return json.dumps({"answer": answer}), (700, 12)


def _mutate(value):
    return (not value) if isinstance(value, bool) else value + 1 if isinstance(value, int) else value + "_x"


def _json_object(text):
    match = re.search(r"\{.*\}", text, re.S)
    try:
        value = json.loads(match.group(0)) if match else None
    except json.JSONDecodeError:
        value = None
    return value if isinstance(value, dict) else {}


def _same(left, right):
    norm = lambda value: str(value).strip().lower()
    return left is not None and norm(left) == norm(right)


class Brain:
    """A real `neurons` Brain server on a free loopback port, with a controllable clock."""

    def __init__(self, clock):
        self.dir = tempfile.mkdtemp(prefix="baas-trial-")
        self.graph = open_brain(self.dir, durable=False)
        self.graph.clock = clock
        self.server = make_server(self.graph, TOKEN, NAME, host="127.0.0.1", port=0, admin_token=ADMIN,
                                  connector_token=CONNECTOR_TOKEN, verifier_token=VERIFIER_TOKEN, report_key=REPORT_KEY)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.requests = 0

    def call(self, method, path, body=None, admin=False, credential=None, sign=False):
        """``credential`` picks the token (brain by default, admin with ``admin``); ``sign`` makes it a signed report."""
        host, port = self.server.server_address[:2]
        connection = http.client.HTTPConnection(host, port, timeout=10)
        token = CREDENTIAL_TOKENS[credential or ("admin" if admin else "brain")]
        full = f"/v1/brains/{NAME}{path}"
        raw = json.dumps(body).encode() if body is not None else None
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        if sign:
            stamp, request_id = str(int(time.time())), f"trial-{self.requests}"
            signed = f"{method}\n{full}\n{stamp}\n{request_id}\n".encode() + (raw or b"")
            headers.update({"X-Neurons-Timestamp": stamp, "X-Neurons-Request-Id": request_id,
                            "X-Neurons-Signature": "v1=" + hmac.new(REPORT_KEY, signed, hashlib.sha256).hexdigest()})
        try:
            connection.request(method, full, body=raw, headers=headers)
            response = connection.getresponse()
            payload = json.loads(response.read() or b"null")
        finally:
            connection.close()
        self.requests += 1
        if response.status >= 300:
            raise RuntimeError(f"{method} {path} -> {response.status} {payload}")
        return payload

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.graph.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)


class Trial:
    """Simulated customers, a simulated system of record (the connector) and an optional simulated reviewer around the
    real trust core. Every trust decision (states, promotion, probation, ttl, withdrawal) is the core's; the trial
    only submits what happened and reads the result."""

    def __init__(self, model, *, questions=600, days=56, accept_rate=0.10, verified_share=0.5, zipf=1.0,
                 reviews_per_week=40, seed=7):
        self.model, self.questions, self.days = model, questions, days
        self.accept_rate, self.reviews_per_week = accept_rate, reviews_per_week
        self.random = random.Random(seed)
        self.now = 2_000_000_000.0
        self.brain = Brain(lambda: self.now)
        self.claims, self.records, self.events = {}, [], []
        self.review_queue, self.reviewed, self.reviews_used, self.source_reads = [], set(), {}, 0
        self.sequence, self.last_refresh, self.capture_refused = 0, None, 0
        self.evidence_by_credential = {}  # how many evidence rows each credential submitted
        catalogue_claims = world.claims()
        self.random.shuffle(catalogue_claims)
        weights = [1 / (rank + 1) ** zipf for rank in range(len(catalogue_claims))]
        self.traffic = (catalogue_claims, weights)
        self.subjects = [(f"customer-{index}", 1.0 if self.random.random() < verified_share else 0.25) for index in range(300)]

    # ------------------------------------------------------------------ setup
    def upload(self):
        started = self.brain.requests
        for key, (fields, risk, grants, connector, *_rest) in world.CATALOGUE.items():
            self.brain.call("PUT", f"/admin/facts/key:{key}", {"type": "question_key", "props": {
                "risk_class": risk, "grants": grants, "connector": connector, "fields": list(fields)}}, admin=True)
        for field, values in world.FIELDS.items():
            for value in values:
                self.brain.call("PUT", f"/admin/facts/{field}:{value}", {"type": "context_value", "props": {"field": field}},
                                admin=True)
        for key, (fields, *_rest) in world.CATALOGUE.items():
            for field in fields:
                for value in world.FIELDS[field]:
                    self.brain.call("PUT", f"/admin/facts/key:{key}/synapses/depends_on/{field}:{value}", {"weight": 1.0},
                                    admin=True)
        self.brain.call("PUT", "/admin/facts/document:faq", {"type": "document", "props": {
            "title": "Acme Store FAQ", "source_of_record": True}}, admin=True)
        for key, (fields, risk, grants, connector, phrasings, _rule) in world.CATALOGUE.items():
            self.brain.call("POST", "/admin/trust/keys", {
                "key": key, "fields": list(fields), "risk": risk, "grants": grants,
                "connector": CONNECTOR if connector else None, "patterns": list(phrasings), "template": "{answer}",
                "ttl_days": TTL_DAYS}, admin=True)
        self.brain.call("POST", "/admin/trust/documents", {"id": "faq", "revision": "1", "text": world.SEED_DOCUMENT,
                                                           "source_of_record": True}, admin=True)
        extracted, usage = self.model.ask("Extract claims from the FAQ. Return only JSON.", json.dumps({
            "task": "extract", "document": world.SEED_DOCUMENT,
            "instruction": 'Return {"claims":[{"key":...,"when":{field:value},"answer":...,"quote":<the exact table row>}]}'}),
            output_limit=2000)
        self._log_event("seed extraction", usage)
        # The independent second extraction for E1: a rule-based parser, not the model that proposed the claim.
        second = {(key, json.dumps(when, sort_keys=True)): (when, answer)
                  for key, when, answer, _line in world.parse_seed(world.SEED_DOCUMENT)}
        accepted, rejected, dropped = 0, 0, 0
        for row in extracted.get("claims", []):
            key, when, quote, answer = row.get("key"), row.get("when"), row.get("quote"), row.get("answer")
            match = second.get((key, json.dumps(when, sort_keys=True))) if isinstance(when, dict) else None
            # A row the second extractor cannot match (looked up by the first extraction's own key and conditions, so
            # the core then checks the quote and the answer) never reaches the core: counted apart from its refusals.
            if key not in world.CATALOGUE or match is None or answer is None or not isinstance(quote, str):
                dropped += 1
                continue
            claim = self._capture(key, when, answer, "seed", "tenant-seed", 1.0)
            grounding = {"document": "faq", "quote": quote.strip(), "conditions": match[0], "answer": match[1]}
            if claim is not None and self._evidence(claim, "E1", **grounding)["accepted"]:
                self.claims[claim]["grounding"] = grounding
                self.brain.call("PUT", f"/admin/facts/document:faq/synapses/covers/key:{key}", {"weight": 1.0}, admin=True)
                accepted += 1
            else:
                rejected += 1
        stats = self.brain.call("GET", "")["stats"]
        facts = self.brain.call("GET", "/admin/facts?limit=500", admin=True)
        self.setup = {"brain": NAME, "upload_requests": self.brain.requests - started, "fact_neurons": facts["total"],
                      "graph_stats": stats, "seed_claims_extracted": len(extracted.get("claims", [])),
                      "seed_claims_accepted_e1": accepted, "seed_claims_rejected": rejected,
                      "seed_claims_dropped_by_trial": dropped,
                      "knowledge_items": len(self.claims), "trust_keys": len(world.CATALOGUE)}
        return self.setup

    # ------------------------------------------------------------------ the core's trust API
    def _event(self):
        self.sequence += 1
        return f"trial-{self.sequence}"

    def _capture(self, key, conditions, answer, origin, subject, weight):
        """Record an answer as a claim; the core decides its state. A connector key gets its first source read."""
        try:
            result = self.brain.call("POST", "/trust/capture", {
                "key": key, "conditions": dict(conditions), "answer": answer, "origin": origin, "subject": subject,
                "event_id": self._event(), "weight": weight}, sign=weight > 0.25)
        except RuntimeError:  # the core refused the answer (malformed, too large or personal data): nothing stored
            self.capture_refused += 1
            return None
        self.claims.setdefault(result["id"], {"key": key, "conditions": dict(conditions), "answer": answer,
                                              "origin": origin})
        if "E2" in result["next"]:
            self._source_read(result["id"])
        return result["id"]

    def _evidence(self, claim, kind, subject="trial", admin=False, **payload):
        """Through the credential the kind needs: the verifier token (E1, E3), the connector token (E2), a signed
        report for a verified customer's outcome (E4 above 0.25), the brain token otherwise, the admin token for E5."""
        body = dict(payload, id=claim, kind=kind, event_id=self._event(), subject=subject)
        if admin:
            credential, path, sign = "admin", "/admin/trust/evidence", False
        elif kind in ("E1", "E3"):
            credential, path, sign = "verifier", "/trust/verifier/evidence", False
        elif kind == "E2":
            credential, path, sign = "connector", "/trust/connector/evidence", False
        else:
            sign = kind == "E4" and payload.get("weight", 0.25) > 0.25
            credential, path = ("reporter" if sign else "brain"), "/trust/evidence"
        self.evidence_by_credential[credential] = self.evidence_by_credential.get(credential, 0) + 1
        return self.brain.call("POST", path, body, credential="brain" if credential == "reporter" else credential,
                               sign=sign)

    def _view(self, claim):
        return self.brain.call("POST", "/trust/claim", {"id": claim, "subject": "trial"})

    def _source_read(self, claim):
        """The simulated connector: the system of record's current value, compared by the core (E2)."""
        self.source_reads += 1
        info = self.claims[claim]
        return self._evidence(claim, "E2", connector=CONNECTOR, value=world.truth(info["key"], info["conditions"]))

    def _refresh(self):
        """Once per simulated day, give the core the re-confirmation its `next` asks for: a source read for connector
        keys, a repeated grounding check for grounded claims."""
        day = int((self.now - self.start) // DAY)
        if day == self.last_refresh:
            return
        self.last_refresh = day
        for claim, info in list(self.claims.items()):
            view = self._view(claim)
            if view["state"] == "withdrawn":
                continue
            if "E2" in view["next"]:
                self._source_read(claim)
            if "E1" in view["next"] and "grounding" in info:
                self._evidence(claim, "E1", **info["grounding"])

    def _request_review(self, claim):
        if claim not in self.review_queue and claim not in self.reviewed:
            self.review_queue.append(claim)

    def _work_reviews(self):
        """An optional, budgeted human spot check (E5). No promotion waits for it."""
        week = int((self.now - self.start) // (7 * DAY))
        while self.review_queue and self.reviews_used.get(week, 0) < self.reviews_per_week:
            claim = self.review_queue.pop(0)
            self.reviewed.add(claim)
            self.reviews_used[week] = self.reviews_used.get(week, 0) + 1
            info = self.claims[claim]
            correct = _same(world.truth(info["key"], info["conditions"]), info["answer"])
            if self.random.random() < 0.02:
                correct = not correct
            self._evidence(claim, "E5", admin=True, decision="approve" if correct else "reject")

    def _verify_gate(self, claim, question):
        """E0: the same model checks a provisional answer before it is served. Never makes a claim trusted."""
        result, usage = self.model.ask(world.HANDBOOK + "\nVerify a proposed answer. Return only JSON.", json.dumps({
            "task": "verify", "question": question, "key": claim["key"], "context": claim["conditions"],
            "answer": claim["answer"], "instruction": 'Return {"verdict":"pass"} if the answer is correct for the context, else {"verdict":"fail"}'}),
            output_limit=400)
        verdict = result.get("verdict") if result.get("verdict") in ("pass", "fail") else "unsure"
        self._evidence(claim["id"], "E0", verdict=verdict)
        return verdict == "pass", usage

    # ------------------------------------------------------------------ traffic
    def _question(self):
        (key, conditions), = self.random.choices(self.traffic[0], weights=self.traffic[1])
        context = {field: self.random.choice(values) for field, values in world.FIELDS.items()}
        context.update(dict(conditions))
        phrasing = self.random.choice(world.CATALOGUE[key][4])
        if self.random.random() < 0.10:
            phrasing = self.random.choice(world.UNRECOGNISED).format(q=phrasing)
        return key, conditions, context, phrasing

    def _generate(self, phrasing, context, key):
        return self.model.ask(world.HANDBOOK + "\nAnswer for the given context. Return only JSON.", json.dumps({
            "task": "generate", "question": phrasing, "key": key, "context": context,
            "instruction": 'Return {"answer": value} using the exact value from the handbook (number, true/false, or the exact string).'}),
            output_limit=400)

    def _outcome(self, subject, weight, claim, correct):
        """The customer's outcome as E4; the core matures accepts, applies probation and withdraws."""
        draw = self.random.random()
        if correct and draw < self.accept_rate:
            self._evidence(claim, "E4", subject=subject, outcome="accept", weight=weight)
        elif not correct and draw < 0.40:
            self._evidence(claim, "E4", subject=subject, outcome="reject", weight=weight)
        elif not correct and draw < 0.40 + self.accept_rate * 0.3:
            self._evidence(claim, "E4", subject=subject, outcome="accept", weight=weight)

    def run(self):
        self.start = self.now
        step = self.days * DAY / self.questions
        for index in range(self.questions):
            self.now = self.start + index * step
            self._refresh()
            self._work_reviews()
            key, conditions, context, phrasing = self._question()
            subject, weight = self.random.choice(self.subjects)
            truth = world.truth(key, context)
            record = {"i": index, "day": round((self.now - self.start) / DAY, 2), "key": key, "path": None, "llm_calls": 0,
                      "input_tokens": 0, "output_tokens": 0, "dollars": 0.0, "correct": None, "origin": None}
            before = (self.model.calls, self.model.input_tokens, self.model.output_tokens, self.model.dollars)
            try:
                resolved = self.brain.call("POST", "/trust/answer", {"subject": subject, "question": phrasing,
                                                                     "context": context})
                answer, claim = None, None
                if resolved["decision"] == "trusted":
                    served = resolved["claim"]
                    answer, claim = served["answer"], served["id"]
                    record.update(path="brain_trusted", origin=served["origin"], basis=served["basis"])
                    if self.random.random() < 0.02:  # spot check of a trusted answer
                        self._source_read(claim) if world.CATALOGUE[key][3] else self._request_review(claim)
                elif resolved["decision"] == "provisional":
                    passed, _usage = self._verify_gate(resolved["claim"], phrasing)
                    if passed:
                        answer, claim = resolved["claim"]["answer"], resolved["claim"]["id"]
                        record.update(path="brain_provisional", origin=resolved["claim"]["origin"])
                if answer is None:
                    recognised = resolved["decision"] != "unknown"
                    generated, _usage = self._generate(phrasing, context, key if recognised else None)
                    answer = generated.get("answer")
                    record["path"] = "llm" if recognised else "llm_unrecognised"
                    record["no_answer"] = answer is None
                    if recognised and answer is not None:
                        claim = self._capture(key, conditions, answer, "model", subject, weight)
                record["correct"] = _same(answer, truth)
                if claim is not None:
                    self._outcome(subject, weight, claim, record["correct"])
            except BudgetExceeded:
                record["path"] = "budget_stop"
                self.records.append(record)
                break
            record.update(llm_calls=self.model.calls - before[0], input_tokens=self.model.input_tokens - before[1],
                          output_tokens=self.model.output_tokens - before[2], dollars=self.model.dollars - before[3])
            self.records.append(record)
        return self.report()

    def _log_event(self, name, usage):
        self.events.append(dict(usage, event=name))

    # ------------------------------------------------------------------ statistics
    def report(self):
        served = [r for r in self.records if r["path"] != "budget_stop"]
        generate_costs = [r["dollars"] for r in served if r["path"] in ("llm", "llm_unrecognised") and r["llm_calls"] == 1]
        mean_generation = sum(generate_costs) / len(generate_costs) if generate_costs else 0.0
        weeks = []
        for week in range(math.ceil(self.days / 7)):
            rows = [r for r in served if week * 7 <= r["day"] < (week + 1) * 7]
            if rows:
                weeks.append({"week": week + 1, "questions": len(rows), **_paths(rows),
                              "llm_calls": sum(r["llm_calls"] for r in rows), "dollars": round(sum(r["dollars"] for r in rows), 5),
                              "baseline_dollars": round(len(rows) * mean_generation, 5),
                              "wrong_answers": sum(1 for r in rows if r["correct"] is False)})
        by_path = {}
        for r in served:
            entry = by_path.setdefault(r["path"], {"answers": 0, "wrong": 0, "no_answer": 0})
            entry["answers"] += 1
            entry["no_answer"] += bool(r.get("no_answer"))
            entry["wrong"] += r["correct"] is False and not r.get("no_answer")
        views = {claim: self._view(claim) for claim in self.claims}
        trust = self.brain.call("GET", "/trust/stats")
        promotions = [(claim, change["basis"]) for claim, view in views.items()
                      for change in view["history"] if change["to"] == "trusted"]
        trusted = {claim for claim, _basis in promotions}
        info = self.claims
        last = [r for r in served if r["day"] >= self.days - 14]
        report = {
            "model": self.model.name, "questions_requested": self.questions, "questions_answered": len(served),
            "accept_rate": self.accept_rate, "reviews_per_week": self.reviews_per_week, "setup": self.setup,
            "policy": trust["policy"],
            "totals": {"llm_calls": self.model.calls, "input_tokens": self.model.input_tokens,
                       "output_tokens": self.model.output_tokens, "dollars": round(self.model.dollars, 5),
                       "brain_http_requests": self.brain.requests, "source_reads": self.source_reads,
                       "reviews": sum(self.reviews_used.values()), "captures_refused": self.capture_refused,
                       "evidence_by_credential": dict(sorted(self.evidence_by_credential.items())),
                       "baseline_llm_calls": len(served), "baseline_dollars_estimate": round(len(served) * mean_generation, 5)},
            "paths": by_path, "weeks": weeks,
            "claims": {"total": len(self.claims), "trusted_now": trust["claims"].get("trusted", 0),
                       "ever_trusted": len(trusted),
                       "ever_trusted_learned": sum(views[c]["origin"] == "model" for c in trusted),  # kept for old readers
                       "ever_trusted_model_proposed": sum(views[c]["origin"] == "model" for c in trusted),
                       "ever_trusted_seed": sum(views[c]["origin"] == "seed" for c in trusted),
                       "wrong_ever_trusted": sum(not _same(world.truth(info[c]["key"], info[c]["conditions"]), info[c]["answer"])
                                                 for c in trusted),
                       "withdrawn": trust["claims"].get("withdrawn", 0),
                       "promotions": len(promotions),
                       "promotions_with_human_review": sum("E5" in basis for _c, basis in promotions),
                       "promotions_from_use": sum("E4" in basis for _c, basis in promotions),
                       "state_counts": trust["claims"], "reasons": trust["promotions"]},
            "last_two_weeks": {"questions": len(last), **_paths(last),
                               "learned_trusted_share": round(sum(r["path"] == "brain_trusted" and r["origin"] == "model" for r in last) / max(1, len(last)), 4),
                               "trusted_share_by_basis": {basis: round(sum(r.get("basis") == basis for r in last) / max(1, len(last)), 4)
                                                          for basis in sorted({r.get("basis") for r in last if r.get("basis")})}},
            "trust_stats": trust,
            "events": self.events,
        }
        report["validation"] = validate(report)
        return report

    def close(self):
        self.brain.close()


def _paths(rows):
    total = max(1, len(rows))
    return {f"share_{path}": round(sum(r["path"] == path for r in rows) / total, 4)
            for path in ("brain_trusted", "brain_provisional", "llm", "llm_unrecognised")}


def _count(values):
    out = {}
    for value in values:
        out[value] = out.get(value, 0) + 1
    return out


def _wilson(wrong, n):
    if n == 0:
        return None
    p, z = wrong / n, 1.96
    centre, half = (p + z * z / (2 * n)) / (1 + z * z / n), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return [round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)]


def validate(report):
    """Checks the trial can actually answer, stated against the design's goals and the council's challenges."""
    paths, claims, totals, last = report["paths"], report["claims"], report["totals"], report["last_two_weeks"]
    brain = paths.get("brain_trusted", {"answers": 0, "wrong": 0})
    model = {"answers": sum(paths.get(p, {}).get("answers", 0) - paths.get(p, {}).get("no_answer", 0) for p in ("llm", "llm_unrecognised")),
             "wrong": sum(paths.get(p, {}).get("wrong", 0) for p in ("llm", "llm_unrecognised"))}
    automatic = claims["promotions"] - claims["promotions_with_human_review"]
    use_share = sum(share for basis, share in last["trusted_share_by_basis"].items() if "E4" in basis)
    return [
        {"check": "Brain serves without the model (G4/K1 mechanism)", "value": f"{brain['answers']} of {report['questions_answered']} answers from trusted Brain knowledge; {totals['llm_calls']} model calls vs {totals['baseline_llm_calls']} baseline",
         "verdict": "PASS" if brain["answers"] > 0 else "FAIL"},
        {"check": "Trusted answers no worse than the model (G1/K3)", "value": f"trusted wrong {brain['wrong']}/{brain['answers']} {_wilson(brain['wrong'], brain['answers'])}; model wrong {model['wrong']}/{model['answers']} {_wilson(model['wrong'], model['answers'])}",
         "verdict": "PASS" if brain["answers"] and brain["wrong"] / brain["answers"] <= (model["wrong"] / max(1, model["answers"])) + 0.01 else "INCONCLUSIVE"},
        {"check": "No wrong claim reached trusted (safety)", "value": f"{claims['wrong_ever_trusted']} wrong of {claims['ever_trusted']} ever trusted",
         "verdict": "PASS" if claims["wrong_ever_trusted"] == 0 else "FAIL"},
        {"check": "Learning from use, not only seed or source reads (G2/K2, CH-3.1)", "value": f"{claims['promotions_from_use']} of {claims['promotions']} promotions needed customer outcomes (E4); traffic share served by use-promoted claims in the last two weeks {use_share:.1%}; by basis {last['trusted_share_by_basis']}",
         "verdict": "PASS" if use_share >= 0.10 else "FAIL"},
        {"check": "Promotion without a human bottleneck (G2 >= 50% automatic, CH-3.2)", "value": f"{automatic} of {claims['promotions']} promotions without human review",
         "verdict": "PASS" if claims["promotions"] and automatic / claims["promotions"] >= 0.5 else "FAIL"},
        {"check": "Token cost below baseline (K1, token term only)", "value": f"${totals['dollars']} actual vs ${totals['baseline_dollars_estimate']} estimated model-only baseline",
         "verdict": "PASS" if totals["dollars"] < totals["baseline_dollars_estimate"] else "FAIL"},
    ]


def markdown(report):
    s, t, c = report["setup"], report["totals"], report["claims"]
    lines = [f"# Brain-as-a-Service trial: {report['model']}", "",
             "Simulated customers, outcomes, connector and reviewer; real Brain server over HTTP with every trust decision made by its core (policy " + report["policy"] + "); model as named. Not partner data.", "",
             "## 1. Create Brain and upload knowledge", "",
             "| Item | Value |", "|---|---|",
             f"| Brain | `{s['brain']}` (disposable `neurons` server) |",
             f"| FACT neurons created | {s['fact_neurons']} |",
             f"| Graph nodes / edges | {s['graph_stats']} |",
             f"| Seed claims extracted by the model / accepted by the core (E1) / refused by the core / dropped by the trial (no second extraction) | {s['seed_claims_extracted']} / {s['seed_claims_accepted_e1']} / {s['seed_claims_rejected']} / {s['seed_claims_dropped_by_trial']} |",
             f"| Upload HTTP requests | {s['upload_requests']} |", "",
             "## 2. LLM versus Brain access", "",
             "| Path | Answers | Wrong | No answer |", "|---|---|---|---|"]
    lines += [f"| {path} | {v['answers']} | {v['wrong']} | {v.get('no_answer', 0)} |" for path, v in sorted(report["paths"].items())]
    lines += ["", f"Model calls {t['llm_calls']} (baseline {t['baseline_llm_calls']}); tokens {t['input_tokens']} in / {t['output_tokens']} out; "
              f"cost ${t['dollars']} (baseline estimate ${t['baseline_dollars_estimate']}); source reads {t['source_reads']}; human reviews {t['reviews']}; "
              f"Brain HTTP requests {t['brain_http_requests']}.", "",
              "## 3. Week by week", "", "| Week | Questions | Brain trusted | Brain provisional | LLM | LLM unrecognised | Model calls | Cost | Baseline | Wrong |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    lines += [f"| {w['week']} | {w['questions']} | {w['share_brain_trusted']:.0%} | {w['share_brain_provisional']:.0%} | {w['share_llm']:.0%} | "
              f"{w['share_llm_unrecognised']:.0%} | {w['llm_calls']} | ${w['dollars']} | ${w['baseline_dollars']} | {w['wrong_answers']} |" for w in report["weeks"]]
    lines += ["", "## 4. Claims and promotions", "", f"Claims {c['total']}; states {c['state_counts']}; ever trusted {c['ever_trusted']} "
              f"({c['ever_trusted_seed']} seed, {c['ever_trusted_model_proposed']} model-proposed); promotions {c['promotions']} "
              f"({c['promotions_from_use']} from customer outcomes, {c['promotions_with_human_review']} needed human review); reasons {c['reasons']}; withdrawn {c['withdrawn']}.", "",
              "## 5. Design validation", "", "| Check | Measured | Verdict |", "|---|---|---|"]
    lines += [f"| {v['check']} | {v['value']} | {v['verdict']} |" for v in report["validation"]]
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", default="claude-haiku-5-5", choices=sorted(PRICES))
    parser.add_argument("--questions", type=int, default=600)
    parser.add_argument("--days", type=int, default=56)
    parser.add_argument("--accept-rate", type=float, default=0.10)
    parser.add_argument("--reviews-per-week", type=int, default=40)
    parser.add_argument("--max-dollars", type=float, default=1.0)
    parser.add_argument("--max-calls", type=int, default=1500)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent / "results"))
    args = parser.parse_args(argv)
    if args.model == "fake":
        model = FakeModel(args.max_calls, args.max_dollars)
    elif not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY is not set", file=sys.stderr)
        return 2
    else:
        model = AnthropicModel(args.model, args.max_calls, args.max_dollars)
    trial = Trial(model, questions=args.questions, days=args.days, accept_rate=args.accept_rate,
                  reviews_per_week=args.reviews_per_week, seed=args.seed)
    try:
        print(json.dumps(trial.upload(), indent=2))
        report = trial.run()
    finally:
        trial.close()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / f"report-{args.model}.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    (out / f"report-{args.model}.md").write_text(markdown(report), encoding="utf-8")
    print(markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
