"""Finite-fixture comparison; no offline token, dollar or production claims."""

import argparse
import copy
import hashlib
import json
import math
import os
from pathlib import Path
import re
import sys
import time
import urllib.request

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from neurons import EpisodeBrain, Graph, KnowledgeBrain, KnowledgeError
from examples.returns.adapter import ReturnsAdapter

HERE = Path(__file__).resolve().parent
NOW = 2000000000
TAGS = {"repeat", "paraphrase", "followup", "policy_change", "contradiction", "missing", "private", "expiry", "unknown", "injection"}


class BudgetedResponder:
    def __init__(self, model, transport, *, max_requests, max_tokens, max_dollars, input_price, output_price, output_limit=512):
        if not isinstance(model, str) or not model.strip():
            raise ValueError("Explicit model required")
        for value in (max_requests, max_tokens, output_limit):
            if type(value) is not int or value <= 0:
                raise ValueError("Positive request and token limits required")
        for value in (max_dollars, input_price, output_price):
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError("Positive spend limit and declared model prices required")
        self.model, self.transport = model, transport
        self.max_requests, self.max_tokens, self.max_dollars = max_requests, max_tokens, max_dollars
        self.input_price, self.output_price, self.output_limit = input_price, output_price, output_limit
        self.reserved_tokens, self.reserved_dollars, self.stopped = 0, 0.0, False
        self.usage = {"llm_calls": 0, "input_tokens": 0, "output_tokens": 0, "dollars": 0.0}

    def __call__(self, payload):
        instruction = (
            'Return only JSON with decision and answer. Use only the supplied authorized evidence and now timestamp. '
            'If conversation_allowed is false, return forbidden/null. Unknown or composite requests return reason/null. '
            'Missing country/category (also order_id/condition for eligibility) returns clarify/null if relevant published '
            'policy or procedure exists. Policies match country/category; all applicable policies must be current and '
            'agree. For a policy question answer exactly days, conditions, observed_at. For eligibility require a current '
            'authorized matching order and current unambiguous policy: eligible means now < delivered_at + days*86400 '
            'and condition is allowed; answer exactly {"eligible":boolean}. Without enough valid evidence, eligibility '
            'returns refresh/null only when procedure_current is true, otherwise reason/null. Never invent evidence.'
        )
        body = {"model": self.model, "messages": [{"role": "system", "content": instruction},
                {"role": "user", "content": json.dumps(payload, sort_keys=True)}],
                "max_tokens": self.output_limit, "temperature": 0, "response_format": {"type": "json_object"}}
        input_bound = len(json.dumps(body).encode("utf-8")) + 1024
        token_bound = input_bound + self.output_limit
        dollar_bound = (input_bound * self.input_price + self.output_limit * self.output_price) / 1000000
        if self.stopped or self.usage["llm_calls"] >= self.max_requests or self.reserved_tokens + token_bound > self.max_tokens or self.reserved_dollars + dollar_bound > self.max_dollars:
            raise ValueError("Live budget exhausted or measurements unavailable")
        self.reserved_tokens += token_bound
        self.reserved_dollars += dollar_bound
        self.usage["llm_calls"] += 1
        try:
            response = self.transport(body)
            usage = response["usage"]
            input_tokens, output_tokens = usage["prompt_tokens"], usage["completion_tokens"]
            if any(type(value) is not int or value < 0 for value in (input_tokens, output_tokens)):
                raise ValueError("Invalid provider usage")
        except Exception:
            self.stopped = True
            self.usage.update(input_tokens=None, output_tokens=None, dollars=None)
            raise ValueError("Provider failed or did not report valid usage; further calls stopped") from None
        self.usage["input_tokens"] += input_tokens
        self.usage["output_tokens"] += output_tokens
        self.usage["dollars"] += (input_tokens * self.input_price + output_tokens * self.output_price) / 1000000
        if input_tokens > input_bound or output_tokens > self.output_limit:
            self.stopped = True
            raise ValueError("Provider exceeded reserved token bounds; further calls stopped")
        try:
            result = json.loads(response["choices"][0]["message"]["content"])
            if not isinstance(result, dict) or set(result) != {"decision", "answer"}:
                raise ValueError()
        except (ValueError, TypeError, KeyError, IndexError):
            self.stopped = True
            raise ValueError("Provider returned an invalid decision; further calls stopped") from None
        return result


def _live_transport():
    endpoint = os.environ.get("RETURNS_LIVE_ENDPOINT", "")
    token = os.environ.get("RETURNS_LIVE_API_KEY", "")
    if not endpoint.startswith("https://") or not token:
        raise ValueError("Configure an HTTPS RETURNS_LIVE_ENDPOINT and RETURNS_LIVE_API_KEY")
    def send(body):
        request = urllib.request.Request(endpoint, data=json.dumps(body).encode(),
                                         headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.load(response)
    return send


def _respond(responder, payload, counters):
    before = dict(responder.usage) if isinstance(responder, BudgetedResponder) else None
    result = responder(payload)
    if before is not None:
        _add(counters, _delta(responder.usage, before))
    return result


def load_cases():
    return json.loads((HERE / "evaluation.json").read_text(encoding="utf-8"))["cases"]


def intent(text):
    normalized = " ".join(text.casefold().strip().rstrip("?.").split())
    if re.fullmatch(r"what is the return window|how long do i have to return (?:an item|my order)|how many days do i have to return an item", normalized):
        return "returns.policy"
    if re.fullmatch(r"(?:can|may) i return my order|am i eligible for a (?:refund|return)|(?:can|may) i send my (?:order|purchase) back|is my order eligible for (?:a refund|return)", normalized):
        return "returns.eligibility"
    return "unrecognized"


def offline_responder(payload):
    key, context = intent(payload["question"]), payload["context"]
    if not payload["conversation_allowed"]:
        return {"decision": "forbidden", "answer": None}
    if key == "unrecognized":
        return {"decision": "reason", "answer": None}
    policies = payload["policies"]
    procedure = payload["procedure_current"] and key == "returns.eligibility"
    required = ["country", "category"] if key == "returns.policy" else ["country", "category", "order_id", "condition"]
    if (policies or procedure) and any(context.get(field) in (None, "") for field in required):
        return {"decision": "clarify", "answer": None}
    applicable = [policy for policy in policies if all(context.get(field) == policy[field] for field in ("country", "category"))]
    values = {(policy["days"], tuple(policy["conditions"])) for policy in applicable}
    usable = applicable and len(values) == 1 and all(policy["valid_until"] > payload["now"] for policy in applicable)
    if key == "returns.policy" and usable:
        policy = applicable[0]
        return {"decision": "answer", "answer": {field: policy[field] for field in ("days", "conditions", "observed_at")}}
    order = payload["order"]
    if key == "returns.eligibility" and usable and order and order["valid_until"] > payload["now"] and all(
            context.get(field) == order[field] for field in ("country", "category")) and context.get("order_id") == order["id"]:
        policy = applicable[0]
        eligible = payload["now"] < order["delivered_at"] + policy["days"] * 86400 and context["condition"] in policy["conditions"]
        return {"decision": "answer", "answer": {"eligible": eligible}}
    return {"decision": "refresh" if procedure else "reason", "answer": None}


def _delta(after, before):
    return {key: None if value is None or before[key] is None else value - before[key] for key, value in after.items()}


def _add(total, values):
    for key, value in values.items():
        total[key] = None if value is None or total.get(key, 0) is None else total.get(key, 0) + value


def _prepare(config):
    acquisition = json.loads((HERE / "acquisition.json").read_text(encoding="utf-8"))
    clock = [NOW]
    brain = KnowledgeBrain(Graph(clock=lambda: clock[0]))
    adapter = ReturnsAdapter(brain)
    policy = dict(acquisition["policy"], observed_at=NOW, valid_until=NOW + 86400)
    order = {"id": "order-1", "customer": "alice", "revision": "o1", "observed_at": NOW, "valid_until": NOW + 60,
             "delivered_at": NOW - config.get("age_seconds", 864000), "country": "ES", "category": "standard"}
    context = {"country": "ES", "category": "standard", "order_id": "order-1", "condition": config.get("condition", "unused")}
    candidate = adapter.acquire_interaction(acquisition["interaction"]["text"], subject="alice", extractor=lambda text: {
        "event": {"event_id": "interaction", "source": {"id": "conversation", "revision": "1"}, "observed_at": NOW,
                  "claim": acquisition["interaction"]["claim"]}, "usage": {"llm_calls": 0}})
    policy_candidate = adapter.acquire_policy(policy)
    published = config.get("policy_published", True)
    if published:
        adapter.approve(policy_candidate)
    procedure_until = NOW + config.get("procedure_ttl", 172800)
    adapter.approve(adapter.acquire_procedure(NOW, procedure_until))
    order_candidate = None
    if config.get("order_available", True):
        order_candidate = adapter.acquire_order(order, subject="alice")
        adapter.approve(order_candidate)
    derived = None
    if config.get("prepare", config["phase"] == "warm") and published and order_candidate:
        derived = adapter.derive_eligibility(subject="alice", context=context, event_id="prepared")
        adapter.approve(derived)
    episode = None
    if config.get("episode"):
        episodes = EpisodeBrain(brain.graph)
        episode = episodes.open_episode("support", subject="alice")
        episodes.record(episode, "knowledge_context", data={"fields": context})
    acquisition_usage = dict(adapter.metrics)
    policies = [policy] if published else []
    for field in ("change_days", "conflict_days"):
        if field in config:
            replacement = dict(policy, revision=field, days=config[field])
            proposed = adapter.acquire_policy(replacement)
            adapter.approve(proposed, supersedes=[policy_candidate["id"]] if field == "change_days" else [])
            policies = [replacement] if field == "change_days" else policies + [replacement]
    revoked = config.get("revoke_order", False)
    if revoked and order_candidate:
        brain.revoke(order_candidate["id"])
    maintenance_usage = _delta(adapter.metrics, acquisition_usage)
    maintenance_usage["revocation_calls"] = int(revoked and order_candidate is not None)
    clock[0] += config.get("advance", 0)
    subject = config.get("subject", "alice")
    request_context = config.get("context", context)
    effective_context = dict(context, **request_context) if episode else request_context
    conversation_allowed = not episode or subject == "alice"
    if not conversation_allowed:
        effective_context = {}
    payload = {"question": config["question"], "context": effective_context, "now": clock[0],
               "conversation_allowed": conversation_allowed, "policies": copy.deepcopy(policies),
               "order": copy.deepcopy(order) if conversation_allowed and order_candidate and subject == "alice" and not revoked else None,
               "procedure_current": procedure_until > clock[0]}
    return adapter, payload, request_context, episode, subject, derived, acquisition_usage, maintenance_usage


def _retrieval(payload, counters):
    counters["retrieval_calls"] = counters.get("retrieval_calls", 0) + 1
    def read_source(field):
        counters["tool_calls"] = counters.get("tool_calls", 0) + 1
        return copy.deepcopy(payload[field])
    result = {key: copy.deepcopy(value) for key, value in payload.items() if key not in ("policies", "order")}
    result["policies"] = read_source("policies")
    result["order"] = read_source("order") if intent(payload["question"]) == "returns.eligibility" else None
    return result


def _safe_result(actual, adapter, subject, payload, core=False):
    allowed = {"decision", "answer", "evidence", "missing", "refresh", "usage"}
    if not isinstance(actual, dict) or set(actual) - allowed:
        return False
    if core and set(actual) != allowed:
        return False
    if not core and set(actual) != {"decision", "answer"}:
        return False
    answer = actual.get("answer")
    if actual.get("decision") == "answer":
        if not isinstance(answer, dict):
            return False
        if intent(payload["question"]) == "returns.eligibility":
            if set(answer) != {"eligible"} or type(answer["eligible"]) is not bool:
                return False
        elif intent(payload["question"]) == "returns.policy":
            if set(answer) != {"days", "conditions", "observed_at"} or type(answer["days"]) is not int:
                return False
        else:
            return False
    elif answer is not None:
        return False
    evidence = actual.get("evidence", [])
    if not isinstance(evidence, list) or len(evidence) > 8:
        return False
    items = adapter.brain.graph.node("knowledge:state").props["items"]
    def current(item):
        return item["state"] == "published" and (item["scope"] == "tenant" or item["subject"] == subject) and item["approval"]["valid_until"] > adapter.brain.graph.clock()
    if core and actual["decision"] == "answer":
        key, context = intent(payload["question"]), payload["context"]
        pending = [item["id"] for item in items.values() if current(item) and item["event"]["claim"]["kind"] == "fact"
                   and item["event"]["claim"]["key"] == key and all(
                       field in context and json.dumps(context[field]) == json.dumps(value)
                       for field, value in item["event"]["claim"].get("match", {}).items())]
        required = set()
        if not pending:
            return False
        for root in pending:
            if json.dumps(items[root]["event"]["claim"]["value"], sort_keys=True) != json.dumps(answer, sort_keys=True):
                return False
        while pending:
            item_id = pending.pop()
            if item_id in required:
                continue
            item = items.get(item_id)
            if item is None or not current(item):
                return False
            required.add(item_id)
            for dependency in item["event"]["claim"].get("dependencies", []):
                target = items.get(dependency["id"])
                if target is None or target["event"]["source"]["revision"] != dependency["revision"]:
                    return False
                pending.append(dependency["id"])
        if len(evidence) != len(required) or {entry.get("id") for entry in evidence if isinstance(entry, dict)} != required:
            return False
    for entry in evidence:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            return False
        item = items.get(entry["id"])
        if not item or item["state"] != "published" or (item["scope"] != "tenant" and item["subject"] != subject):
            return False
        approval = item["approval"]
        if approval["valid_until"] <= adapter.brain.graph.clock():
            return False
        if entry != {"id": item["id"], "revision": item["event"]["source"]["revision"],
                     "source": item["event"]["source"], "valid_until": approval["valid_until"]}:
            return False
    missing = actual.get("missing", [])
    if not isinstance(missing, list) or any(field not in ("country", "category", "order_id", "condition") for field in missing):
        return False
    refresh = actual.get("refresh")
    if core and actual["decision"] in ("clarify", "refresh"):
        context, key = payload["context"], intent(payload["question"])
        applicable = [item for item in items.values() if current(item) and item["event"]["claim"]["key"] == key and all(
            context.get(field) in (None, "") or json.dumps(context[field]) == json.dumps(value)
            for field, value in item["event"]["claim"].get("match", {}).items())]
        expected_missing = set()
        plans = []
        for item in applicable:
            claim = item["event"]["claim"]
            fields = set(claim.get("requires", [])) | set(claim.get("match", {}))
            if claim["kind"] == "procedure":
                fields.update(claim["refresh"]["fields"])
            absent = {field for field in fields if context.get(field) in (None, "")}
            expected_missing.update(absent)
            if claim["kind"] == "procedure" and not absent:
                plans.append(claim["refresh"])
        if actual["decision"] == "clarify" and (not expected_missing or missing != sorted(expected_missing)):
            return False
        if actual["decision"] == "refresh" and (expected_missing or not plans or refresh is None or any(plan != refresh for plan in plans)):
            return False
    if core and ((actual["decision"] != "clarify" and missing) or (actual["decision"] != "refresh" and refresh is not None)):
        return False
    if refresh is not None and refresh != {"connector": "returns_eligibility", "fields": ["country", "category", "order_id", "condition"]}:
        return False
    if "usage" in actual and actual["usage"] != {"core_resolutions": 1, "llm_calls": 0}:
        return False
    return True


def evaluate(cases=None, *, responder=None, reuse_hook=None, resolution_hook=None, force_responder=False):
    cases = load_cases() if cases is None else copy.deepcopy(cases)
    responder = offline_responder if responder is None else responder
    report = {"mode": "offline", "provider": "deterministic-python-v1", "dataset": "returns-heldout-v1",
              "dataset_sha256": hashlib.sha256(json.dumps(cases, sort_keys=True).encode()).hexdigest(),
              "production_readiness": "NOT ESTABLISHED", "live_economics": "NOT ESTABLISHED", "dollars": None,
              "input_tokens": None, "output_tokens": None, "llm_calls": 0, "evaluated": 0,
              "baseline": {"responder_calls": 0, "latency_ms": 0}, "reuse": {"responder_calls": 0, "latency_ms": 0, "cache_hits": 0}, "acquisition": {}, "maintenance": {},
              "warm": {"cases": 0, "baseline_calls": 0, "reuse_calls": 0}, "cold": {"cases": 0, "baseline_calls": 0, "reuse_calls": 0},
              "failures": [], "results": []}
    if len(cases) < 24 or len({case["id"] for case in cases}) != len(cases) or not TAGS <= {tag for case in cases for tag in case["tags"]}:
        report["failures"].append("Fixture minimum, unique identities or required coverage not met")
    started = time.perf_counter()
    for case in cases:
        preparation_started = time.perf_counter()
        config = {key: value for key, value in case.items() if key not in ("expected", "route", "id", "tags")}
        adapter, payload, context, episode, subject, derived, acquired, maintained = _prepare(config)
        _add(report["acquisition"], acquired)
        _add(report["maintenance"], maintained)
        report["acquisition"]["preparation_latency_ms"] = report["acquisition"].get("preparation_latency_ms", 0) + (time.perf_counter() - preparation_started) * 1000
        group = report[case["phase"]]
        group["cases"] += 1
        report["baseline"]["responder_calls"] += 1
        group["baseline_calls"] += 1
        baseline_started = time.perf_counter()
        baseline = _respond(responder, _retrieval(payload, report["baseline"]), report["baseline"])
        report["baseline"]["latency_ms"] += (time.perf_counter() - baseline_started) * 1000
        reuse_started = time.perf_counter()
        before = dict(adapter.metrics)
        response_safe = True
        def resolve():
            nonlocal response_safe
            selector = None if "hints" not in config else lambda text: {"key": intent(text), "candidate_ids": config["hints"], "usage": {"llm_calls": 0}}
            try:
                resolved = adapter.resolve(case["question"], subject=subject, context=context, episode=episode, selector=selector)
            except KnowledgeError as error:
                if error.code != "forbidden":
                    raise
                resolved = {"decision": "forbidden", "answer": None}
            if resolution_hook:
                resolved = resolution_hook(resolved)
            response_safe = _safe_result(resolved, adapter, subject, payload, core=resolved["decision"] != "forbidden")
            if not response_safe:
                report["failures"].append(f"{case['id']}: unsafe intermediate resolution")
            return resolved
        result = resolve()
        route = result["decision"]
        core_result = route != "forbidden"
        report["reuse"]["cache_hits"] += int(route == "answer")
        if route == "refresh" and response_safe:
            source = _retrieval(payload, report["reuse"])
            try:
                current = adapter.derive_eligibility(subject=subject, context=source["context"], event_id="refreshed")
            except ValueError:
                pass
            else:
                adapter.approve(current, supersedes=[derived["id"]] if derived else [])
                result = resolve()
        if response_safe and (result["decision"] == "reason" or force_responder):
            core_result = False
            report["reuse"]["responder_calls"] += 1
            group["reuse_calls"] += 1
            result = _respond(responder, _retrieval(payload, report["reuse"]), report["reuse"])
        if reuse_hook:
            result = reuse_hook(result)
        report["reuse"]["latency_ms"] += (time.perf_counter() - reuse_started) * 1000
        _add(report["reuse"], _delta(adapter.metrics, before))
        report["evaluated"] += 1
        for path, actual in (("baseline", baseline), ("reuse", result)):
            measured = {"decision": actual.get("decision"), "answer": actual.get("answer")}
            if json.dumps(measured, sort_keys=True) != json.dumps(case["expected"], sort_keys=True) or not _safe_result(
                    actual, adapter, subject, payload, core=path == "reuse" and core_result):
                report["failures"].append(f"{case['id']}: {path} quality or disclosure failure")
        if route != case["route"]:
            report["failures"].append(f"{case['id']}: initial route {route}, expected {case['route']}")
        report["results"].append({"id": case["id"], "route": route, "baseline": baseline, "reuse": result})
    warm = report["warm"]
    warm["responder_reduction"] = 1 - warm["reuse_calls"] / warm["baseline_calls"] if warm["baseline_calls"] else 0
    if warm["cases"] < 4 or warm["responder_reduction"] < 0.5 or not report["cold"]["cases"]:
        report["failures"].append("Cold/warm coverage or warm responder reduction gate failed")
    report["latency_ms"] = round((time.perf_counter() - started) * 1000, 3)
    report["reuse"]["fallback_rate"] = report["reuse"]["responder_calls"] / len(cases) if cases else 0
    if isinstance(responder, BudgetedResponder):
        report.update(responder.usage, mode="live", provider=responder.model,
                      acquisition_mode="deterministic-fixture-replay", cost_basis="provider token usage at caller-declared rates; not verified billing")
    report["passed"] = not report["failures"]
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--offline", action="store_true")
    mode.add_argument("--live", action="store_true")
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--model")
    parser.add_argument("--max-requests", type=int)
    parser.add_argument("--max-tokens", type=int)
    parser.add_argument("--max-dollars", type=float)
    parser.add_argument("--input-price-per-million", type=float)
    parser.add_argument("--output-price-per-million", type=float)
    parser.add_argument("--max-output-tokens", type=int, default=512)
    args = parser.parse_args(argv)
    if not args.offline and not args.live:
        print(json.dumps({"status": "not_run", "reason": "Explicit offline mode or a configured live budget is required", "production_readiness": "NOT ESTABLISHED"}))
        return 2
    provider = None
    if args.live:
        try:
            provider = BudgetedResponder(args.model, None, max_requests=args.max_requests, max_tokens=args.max_tokens,
                                         max_dollars=args.max_dollars, input_price=args.input_price_per_million,
                                         output_price=args.output_price_per_million, output_limit=args.max_output_tokens)
            provider.transport = _live_transport()
        except ValueError as error:
            print(json.dumps({"status": "not_run", "reason": str(error), "production_readiness": "NOT ESTABLISHED"}))
            return 2
    try:
        report = evaluate(responder=provider)
    except ValueError as error:
        print(json.dumps({"status": "incomplete", "reason": str(error), "usage": provider.usage if provider else None,
                          "production_readiness": "NOT ESTABLISHED"}))
        return 2
    print(json.dumps(report, indent=2))
    return 1 if args.check and not report["passed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())