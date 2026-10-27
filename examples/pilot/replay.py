"""Pilot replay command line: ``check`` validates the partner's inputs; ``replay`` runs them through the trust core.

    python -m examples.pilot.replay check  --catalogue catalogue.json --transcripts transcripts.jsonl
    python -m examples.pilot.replay replay --catalogue catalogue.json --transcripts transcripts.jsonl --out results/

Report-back shadow mode: for every answered question, in time order and with the brain's clock at the question's
time, the trust core is asked what it would have served; the partner's model answer is never changed. The model
answer is then reported (captured) as the app would report it, a customer outcome is attributed only to the claim
equal to the model's answer, and a source read (E2) is taken from the partner's export only when the core asks for
one. Every write goes through ``neurons.trust.dispatch`` with a role, so the core's own authorization applies:
verified customers' outcomes weigh 1.0 as signed reports (``reporter``), everyone else's 0.25 (``caller``), source
reads come only through ``connector``, and nothing submits E5. The brain lives in memory and is discarded."""

import argparse
import json
import os
import sys

from neurons.graph import Graph
from neurons.trust import POLICY_VERSION, TrustBrain, TrustError, dispatch

from . import inputs, report

DAY = 86400.0
RECENT_DAYS = 14
FORMAT = "pilot-replay/1"
VERIFIED, UNVERIFIED = (1.0, "reporter"), (0.25, "caller")


def _canonical(value):
    """Comparison form, as the trust core compares answers: case- and space-insensitive text, one spelling for
    booleans and integral numbers."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(value)) if value.is_integer() else repr(value)
    if isinstance(value, str):
        return " ".join(value.lower().split())
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def same(left, right):
    return left is not None and right is not None and _canonical(left) == _canonical(right)


def _round(value, places=6):
    return None if value is None else round(value, places)


class Replay:
    """Shadow replay of answered transcripts through an in-memory trust core (``self.brain``)."""

    def __init__(self, catalogue):
        self.catalogue = catalogue
        self.now = 0.0
        self.brain = TrustBrain(Graph(clock=lambda: self.now))
        self.risk = {key: "medium" if spec.get("risk") == "grants" else spec.get("risk")
                     for key, spec in catalogue["keys"].items()}
        self.captures_refused = 0
        self.outcomes_refused = 0
        self.source_reads = 0
        self.source_reads_refused = 0

    def _write(self, operation, body, role):
        return dispatch(self.brain, operation, body, role=role)

    def _setup(self):
        for key, spec in sorted(self.catalogue["keys"].items()):
            self._write("keys", dict(spec, key=key), "admin")
        for document in self.catalogue["documents"]:
            self._write("documents", document, "admin")
        for index, claim in enumerate(self.catalogue["seed"]):
            view = self._write("capture", {"key": claim["key"], "conditions": claim["conditions"],
                                           "answer": claim["answer"], "origin": "seed",
                                           "subject": inputs.SEED_SUBJECT, "event_id": f"seed:{index}"}, "caller")
            self._source_read(view)

    def _source_read(self, view):
        """Answer the core's request for a source read from the export, as of now; never from the future."""
        if view is None or "E2" not in view.get("next", ()):
            return
        connector = self.catalogue["keys"][view["key"]].get("connector")
        wanted = {field: _canonical(value) for field, value in view["conditions"].items()}
        entries = [(entry["at"], index, entry) for index, entry in
                   enumerate(self.catalogue["sources"].get(view["key"], ()))
                   if entry["at"] <= self.now
                   and {field: _canonical(value) for field, value in entry["conditions"].items()} == wanted]
        if not connector or not entries:
            return
        _at, _index, entry = max(entries, key=lambda item: item[:2])
        try:
            self._write("evidence", {"id": view["id"], "kind": "E2", "subject": "connector",
                                     "event_id": f"source:{view['id'].rsplit(':', 1)[-1]}:{self.now!r}",
                                     "connector": connector, "value": entry["value"]}, "connector")
            self.source_reads += 1
        except TrustError:
            self.source_reads_refused += 1

    def _replay(self, record):
        self.now = record["at"]
        body = {"subject": record["subject"], "context": record["context"]}
        if record.get("key"):
            body["key"] = record["key"]
        else:
            body["question"] = record["question"]
        try:
            result = self._write("answer", body, "caller")
        except TrustError:
            result = {"decision": "error", "key": None, "claim": None}
        row = {"at": record["at"], "key": result["key"], "decision": result["decision"], "origin": None,
               "labelled": False, "wrong": False, "model_wrong": False, "differs": False, "high_risk": False,
               "accept": record.get("outcome") == "accept", "verified": record.get("verified") is True,
               "usage": record.get("usage") or {}}
        served = result["claim"] if result["decision"] == "trusted" else None
        if served is not None:
            basis = set((served["basis"] or "").split("+"))
            row.update(origin=served["origin"], differs=not same(served["answer"], record["model_answer"]),
                       high_risk=self.risk[served["key"]] == "high" and not basis & {"E2", "E5"})
            if record.get("truth") is not None:  # a blank label cell exported as null is unlabelled
                row.update(labelled=True, wrong=not same(served["answer"], record["truth"]),
                           model_wrong=not same(record["model_answer"], record["truth"]))
            self._source_read(served)
        if result["decision"] not in ("trusted", "provisional", "miss"):
            return row
        weight, role = VERIFIED if row["verified"] else UNVERIFIED
        fields = self.catalogue["keys"][result["key"]]["fields"]
        try:
            captured = self._write("capture", {
                "key": result["key"], "conditions": {field: record["context"][field] for field in fields},
                "answer": record["model_answer"], "origin": "model", "subject": record["subject"],
                "event_id": f"capture:{record['id']}", "weight": weight}, role)
        except TrustError:
            self.captures_refused += 1
            return row
        self._source_read(captured)
        # The design's shadow attribution rule. It always holds here, because the captured claim is the one whose
        # answer is the model's (capture identity includes the answer); it is kept so the rule stays explicit.
        if record.get("outcome") and same(captured["answer"], record["model_answer"]):
            try:
                self._write("evidence", {"id": captured["id"], "kind": "E4", "subject": record["subject"],
                                         "event_id": f"outcome:{record['id']}", "outcome": record["outcome"],
                                         "weight": weight}, role)
            except TrustError:  # e.g. a claim at its row limit; the core refuses, the replay goes on
                self.outcomes_refused += 1
        return row

    def run(self, records):
        """Replay ``records`` (as ``inputs.read_transcripts`` returns them) and return the report."""
        records = sorted(records, key=lambda record: (record["at"], record.get("line", 0)))
        self.now = records[0]["at"]  # seeds load at the first record's time, so a known source read confirms them
        self._setup()
        rows = [self._replay(record) for record in records]
        return self._report(records, rows)

    # ------------------------------------------------------------------ report

    def _report(self, records, rows):
        first, last = rows[0]["at"], rows[-1]["at"]
        days = max(1.0, (last - first) / DAY)
        recent = [row for row in rows if row["at"] >= last - RECENT_DAYS * DAY]
        trusted = [row for row in rows if row["decision"] == "trusted"]

        def share(selected, among):
            return _round(len(selected) / len(among)) if among else None

        decisions = {}
        for row in rows:
            decisions[row["decision"]] = decisions.get(row["decision"], 0) + 1
        labelled = [row for row in trusted if row["labelled"]]
        wrong = sum(row["wrong"] for row in labelled)
        stats = self.brain.stats()
        by_basis = dict(sorted(stats["promotions"].items()))
        total = sum(by_basis.values())
        automatic = sum(count for basis, count in by_basis.items() if "E5" not in basis)
        from_use = sum(count for basis, count in by_basis.items() if "E4" in basis)
        economics_in = self.catalogue["economics"]
        learned_recent = share([row for row in recent if row["decision"] == "trusted" and row["origin"] == "model"],
                               recent)
        economics = None
        if economics_in is not None:
            value = (learned_recent or 0.0) * economics_in["monthly_questions"] * economics_in["cost_per_model_call"]
            cost = economics_in["monthly_hosting"] + economics_in["review_hours"] * economics_in["hourly_rate"]
            economics = {"monthly_value": _round(value, 4), "monthly_cost": _round(cost, 4),
                         "net": _round(value - cost, 4)}
        result = {
            "format": FORMAT, "policy": POLICY_VERSION,
            "inputs": {"records": len(rows), "keys": len(self.catalogue["keys"]),
                       "labelled": sum(record.get("truth") is not None for record in records),
                       "outcomes": sum(record.get("outcome") is not None for record in records),
                       "days": _round(days, 4)},
            "decisions": dict(sorted(decisions.items())),
            "trusted_hit_rate": {
                "overall": share(trusted, rows),
                "last_14_days": share([row for row in recent if row["decision"] == "trusted"], recent),
                "seed": share([row for row in trusted if row["origin"] == "seed"], rows),
                "learned": share([row for row in trusted if row["origin"] == "model"], rows),
                "learned_last_14_days": learned_recent,
            },
            "would_serve": {
                "answers": len(trusted), "differ_from_model": sum(row["differs"] for row in trusted),
                "labelled": len(labelled), "wrong": wrong,
                "wrong_upper_95": _round(report.clopper_pearson_upper(wrong, len(labelled))),
                "model_wrong_on_same": sum(row["model_wrong"] for row in labelled),
                "high_risk_unverified": sum(row["high_risk"] for row in trusted),
            },
            "promotions": {"total": total, "automatic": automatic,
                           "automatic_share": _round(automatic / total) if total else None,
                           "from_use": from_use, "from_use_share": _round(from_use / total) if total else None,
                           "by_basis": by_basis},
            "avoided": {"model_calls": len(trusted),
                        "input_tokens": sum(row["usage"].get("input_tokens", 0) for row in trusted),
                        "output_tokens": sum(row["usage"].get("output_tokens", 0) for row in trusted),
                        "cost": None if economics_in is None else
                        _round(len(trusted) * economics_in["cost_per_model_call"], 4),
                        "label": "tenant-reported"},
            "k2": self._k2(rows, days),
            "economics": economics,
            "captures_refused": self.captures_refused, "outcomes_refused": self.outcomes_refused,
            "source_reads": {"taken": self.source_reads, "refused": self.source_reads_refused},
            "thresholds": dict(self.catalogue["thresholds"]),
        }
        result["verdict"] = report.verdict(result, result["thresholds"])
        return result

    def _k2(self, rows, days):
        """Section 16 inputs per key, counted per record (not per distinct customer). Accept rate p = accepts /
        answered records; mean weight = mean weight of the accepting records (1.0 verified, 0.25 otherwise); askers
        per day = the key's answered records divided by the replay's span in days (at least one); days to three
        weighted accepts = 3 / (p * weight * askers per day).
        Learnable: tenant scope, low or medium risk, no seed claim on the key, a source export (an independent item),
        and, unless the key grants, three accepts within 30 days."""
        seeded = {claim["key"] for claim in self.catalogue["seed"]}
        keys, learnable_records = {}, 0
        for key, spec in sorted(self.catalogue["keys"].items()):
            answered = [row for row in rows if row["key"] == key and row["decision"] not in ("unknown", "error")]
            accepts = [row for row in answered if row["accept"]]
            p = len(accepts) / len(answered) if answered else None
            weight = (sum(VERIFIED[0] if row["verified"] else UNVERIFIED[0] for row in accepts) / len(accepts)
                      if accepts else None)
            per_day = len(answered) / days
            to_three = 3 / (p * weight * per_day) if accepts else None
            grants = spec.get("grants") is True or spec.get("risk") == "grants"
            why = []
            if not answered:
                why.append("no traffic")
            if spec.get("scope", "tenant") != "tenant":
                why.append("subject scope")
            if self.risk[key] == "high":
                why.append("high risk")
            if key in seeded:
                why.append("seeded")
            if not self.catalogue["sources"].get(key):
                why.append("no independent item")
            if not grants and (to_three is None or to_three > 30):
                why.append("too few accepts")
            keys[key] = {"answers": len(answered), "accept_rate": _round(p), "mean_weight": _round(weight),
                         "askers_per_day": _round(per_day), "days_to_three_accepts": _round(to_three),
                         "learnable": not why, "why_not": why}
            learnable_records += len(answered) if not why else 0
        return {"keys": keys, "learnable_share": _round(learnable_records / len(rows)) if rows else None}


def _load(arguments):
    catalogue = inputs.read_catalogue(arguments.catalogue)
    records = inputs.read_transcripts(arguments.transcripts)
    return catalogue, records


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m examples.pilot.replay", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "replay"):
        command = commands.add_parser(name)
        command.add_argument("--catalogue", required=True)
        command.add_argument("--transcripts", required=True)
        if name == "replay":
            command.add_argument("--out", required=True)
    arguments = parser.parse_args(argv)
    try:
        catalogue, records = _load(arguments)
    except inputs.InputError as error:
        for problem in error.problems:
            print(problem, file=sys.stderr)
        print(f"{len(error.problems)} problem(s); nothing was replayed", file=sys.stderr)
        return 1
    if arguments.command == "check":
        for name, value in inputs.summary(catalogue, records).items():
            print(f"{name}: {value}")
        print("inputs are valid")
        return 0
    result = Replay(catalogue).run(records)
    os.makedirs(arguments.out, exist_ok=True)
    with open(os.path.join(arguments.out, "report.json"), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
        handle.write("\n")
    with open(os.path.join(arguments.out, "report.md"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(report.markdown(result))
    print(f"verdict: {result['verdict']['result']}")
    for reason in result["verdict"]["reasons"]:
        print(f"- {reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
