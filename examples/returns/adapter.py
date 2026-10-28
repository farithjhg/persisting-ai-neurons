"""A bounded returns example; source authorization and business rules stay outside the core."""

import math
import re


class ReturnsAdapter:
    def __init__(self, brain):
        self.brain = brain
        self.metrics = {"extraction_calls": 0, "selector_calls": 0, "core_resolutions": 0,
                        "observation_calls": 0, "publication_calls": 0, "llm_calls": 0,
                        "input_tokens": 0, "output_tokens": 0}

    def _usage(self, usage):
        for key in ("llm_calls", "input_tokens", "output_tokens"):
            default = 0 if isinstance(usage, dict) and usage.get("llm_calls") == 0 else None
            value = usage.get(key, default) if isinstance(usage, dict) else None
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError("Invalid provider usage")
            previous = self.metrics[key]
            self.metrics[key] = None if value is None or previous is None else previous + value

    def _dates(self, source):
        now = self.brain.graph.clock()
        for key in ("observed_at", "valid_until"):
            value = source.get(key)
            if type(value) not in (int, float) or not math.isfinite(value):
                raise ValueError("Source times must be finite UTC Unix seconds")
        if not source["observed_at"] <= now < source["valid_until"]:
            raise ValueError("Source evidence must be current")

    def _candidate(self, event, subject, valid_until, scope):
        self.metrics["observation_calls"] += 1
        observed = self.brain.observe(event, subject=subject)
        return dict(observed, valid_until=valid_until, scope=scope)

    def approve(self, candidate, *, supersedes=()):
        self.metrics["publication_calls"] += 1
        return self.brain.publish(candidate["id"], valid_until=candidate["valid_until"],
                                  scope=candidate["scope"], supersedes=supersedes)

    def _provider(self, provider, text):
        try:
            result = provider(text)
        except Exception as error:
            self._usage(getattr(error, "usage", None))
            raise
        try:
            self._usage(result.get("usage"))
        except (AttributeError, ValueError):
            self._usage(None)
            raise
        return result

    def acquire_interaction(self, text, *, subject, extractor):
        self.metrics["extraction_calls"] += 1
        extracted = self._provider(extractor, text)
        self.metrics["observation_calls"] += 1
        return self.brain.observe(extracted["event"], subject=subject)

    def acquire_policy(self, policy):
        self._dates(policy)
        if type(policy.get("days")) is not int or not 1 <= policy["days"] <= 365:
            raise ValueError("Invalid policy window")
        conditions = policy.get("conditions")
        if not isinstance(conditions, list) or not conditions or not all(isinstance(value, str) and value for value in conditions):
            raise ValueError("Invalid policy conditions")
        event = {"event_id": "policy", "source": {"id": "returns-policy", "revision": policy["revision"]},
                 "observed_at": policy["observed_at"], "claim": {
                     "key": "returns.policy", "kind": "fact",
                     "match": {"country": policy["country"], "category": policy["category"]},
                     "value": {"days": policy["days"], "conditions": conditions, "observed_at": policy["observed_at"]}}}
        return self._candidate(event, "policy-curator", policy["valid_until"], "tenant")

    def acquire_procedure(self, observed_at, valid_until):
        self._dates({"observed_at": observed_at, "valid_until": valid_until})
        event = {"event_id": "eligibility-procedure", "source": {"id": "returns-procedure", "revision": str(observed_at)},
                 "observed_at": observed_at, "claim": {"key": "returns.eligibility", "kind": "procedure", "value": None,
                     "refresh": {"connector": "returns_eligibility", "fields": ["country", "category", "order_id", "condition"]}}}
        return self._candidate(event, "policy-curator", valid_until, "tenant")

    def acquire_order(self, order, *, subject):
        self._dates(order)
        if order.get("customer") != subject:
            raise ValueError("Authorized order evidence unavailable")
        delivered = order.get("delivered_at")
        if type(delivered) not in (int, float) or not math.isfinite(delivered) or delivered > order["observed_at"]:
            raise ValueError("Invalid delivery time")
        event = {"event_id": f"{order['id']}:{order['observed_at']}",
                 "source": {"id": "order-source", "revision": order["revision"]}, "observed_at": order["observed_at"],
                 "claim": {"key": "returns.order", "kind": "fact",
                     "match": {"order_id": order["id"], "country": order["country"], "category": order["category"]},
                     "value": {"delivered_at": delivered, "observed_at": order["observed_at"]}}}
        return self._candidate(event, subject, order["valid_until"], "subject")

    def _resolve(self, request, subject):
        self.metrics["core_resolutions"] += 1
        return self.brain.resolve(request, subject=subject)

    def derive_eligibility(self, *, subject, context, event_id):
        policy = self._resolve({"key": "returns.policy", "context": context}, subject)
        order = self._resolve({"key": "returns.order", "context": context}, subject)
        if policy["decision"] != "answer" or order["decision"] != "answer" or not context.get("condition"):
            raise ValueError("Current policy, authorized order and condition are required")
        now = self.brain.graph.clock()
        deadline = order["answer"]["delivered_at"] + policy["answer"]["days"] * 86400
        eligible = now < deadline and context["condition"] in policy["answer"]["conditions"]
        evidence = {entry["id"]: entry for entry in policy["evidence"] + order["evidence"]}
        valid_until = min(entry["valid_until"] for entry in evidence.values())
        if eligible:
            valid_until = min(valid_until, deadline)
        event = {"event_id": event_id, "source": {"id": "returns-rule", "revision": "1"},
                 "observed_at": max(policy["answer"]["observed_at"], order["answer"]["observed_at"]),
                 "claim": {"key": "returns.eligibility", "kind": "fact", "value": {"eligible": eligible},
                     "match": {key: context[key] for key in ("country", "category", "order_id", "condition")},
                     "dependencies": [{"id": entry["id"], "revision": entry["revision"]} for entry in evidence.values()]}}
        return self._candidate(event, subject, valid_until, "subject")

    def resolve(self, text, *, subject, context, episode=None, selector=None):
        if selector is not None:
            self.metrics["selector_calls"] += 1
            selection = self._provider(selector, text)
            request = {"key": selection["key"], "candidate_ids": selection.get("candidate_ids", [])}
        else:
            normalized = " ".join(text.casefold().strip().rstrip("?.").split())
            key = "unrecognized"
            if re.fullmatch(r"what is the return window|how long do i have to return (?:an item|my order)|how many days do i have to return an item", normalized):
                key = "returns.policy"
            elif re.fullmatch(r"(?:can|may) i return my order|am i eligible for a (?:refund|return)|(?:can|may) i send my (?:order|purchase) back|is my order eligible for (?:a refund|return)", normalized):
                key = "returns.eligibility"
            request = {"key": key}
        request["context"] = context
        if episode is not None:
            request["episode"] = episode
        return self._resolve(request, subject)