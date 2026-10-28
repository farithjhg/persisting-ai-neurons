"""Synthetic pilot inputs generated from the trial's returns world (`examples/baas_trial/world.py`).

    python -m examples.pilot.fixtures DIR

writes ``DIR/<name>/catalogue.json`` and ``DIR/<name>/transcripts.jsonl`` for four fixtures:

- ``clean``: an export as a partner would send it. Most keys have a source-of-record export; the model is wrong 3%
  of the time; about 30% of correctly answered customers accept, half of the wrongly answered reject; 40% of
  records carry an expert truth label; economics inputs are included.
- ``wrong-source``: as clean, but the source of record for ``returns.refund_method`` is stale, the model learned the
  same stale policy, and customers cannot tell (they give no outcome on that key), so the Brain trusts wrong answers
  that only the truth labels expose. With honest rejections the core withdraws such claims by itself: a negative
  outcome on a grants key withdraws the claim.
- ``tiny``: the first 30 records of clean, without economics.
- ``no-economics``: clean without the economics inputs.

These fixtures test the tool. A verdict on them says nothing about the idea: that needs a design partner's export.
Generation is deterministic (fixed seed), so the same command always writes the same files."""

import json
import os
import random
import sys

from examples.baas_trial import world

SEED = 20261027
START = 1_767_225_600  # 2026-01-01T00:00:00Z
DAYS = 56
RECORDS = 1800
SUBJECTS = 300
NO_SOURCE = ("warranty.years", "support.phone_hours")  # keys the partner cannot read from a system of record
STALE_KEY = "returns.refund_method"
ECONOMICS = {"cost_per_model_call": 0.01, "monthly_questions": 100000, "monthly_hosting": 60.0,
             "review_hours": 4.0, "hourly_rate": 50.0}


def _wrong(value):
    """A plausible wrong answer of the same type."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    return {"store_credit": "original_payment", "original_payment": "store_credit"}.get(value, value + " (approx.)")


def _contexts(fields):
    contexts = [{}]
    for field in fields:
        contexts = [dict(context, **{field: value}) for context in contexts for value in world.FIELDS[field]]
    return contexts


def catalogue(*, stale=False, economics=True):
    keys, sources = {}, {}
    for key, (fields, risk, grants, _connector, phrasings, _rule) in world.CATALOGUE.items():
        spec = {"fields": list(fields), "risk": risk, "grants": grants, "patterns": list(phrasings), "ttl_days": 30}
        if key not in NO_SOURCE:
            spec["connector"] = "orders"
            sources[key] = []
            for context in _contexts(fields):
                value = world.truth(key, context)
                if stale and key == STALE_KEY:
                    value = _wrong(value)
                sources[key].append({"conditions": context, "value": value, "at": START})
        keys[key] = spec
    result = {"keys": keys, "sources": sources}
    if economics:
        result["economics"] = dict(ECONOMICS)
    return result


def transcripts(*, stale=False):
    rng = random.Random(SEED)
    names = list(world.CATALOGUE)
    popularity = [1.0 / (rank + 1) for rank in range(len(names))]
    subjects = [(f"cust-{index:04d}", rng.random() < 0.5) for index in range(SUBJECTS)]
    rows = []
    for index in range(RECORDS):
        at = START + 3600 + index * (DAYS * 86400 - 7200) // RECORDS
        key = rng.choices(names, weights=popularity)[0]
        fields, _risk, _grants, _connector, phrasings, _rule = world.CATALOGUE[key]
        context = {field: rng.choice(world.FIELDS[field]) for field in fields}
        truth = world.truth(key, context)
        believed = _wrong(truth) if stale and key == STALE_KEY else truth
        answer = _wrong(believed) if rng.random() < 0.03 else believed
        subject, verified = rng.choice(subjects)
        row = {"id": f"r-{index:05d}", "at": at, "subject": subject, "question": rng.choice(phrasings),
               "context": context, "model_answer": answer,
               "usage": {"input_tokens": 850 + rng.randrange(200), "output_tokens": 30 + rng.randrange(30)}}
        correct = answer == truth
        draw = rng.random()
        if stale and key == STALE_KEY:
            pass  # customers cannot tell a stale refund policy from the real one
        elif correct and draw < 0.30:
            row["outcome"] = "accept"
        elif not correct and draw < 0.50:
            row["outcome"] = "reject"
        if verified:
            row["verified"] = True
        if rng.random() < 0.40:
            row["truth"] = truth
        rows.append(row)
    return rows


def _write(folder, catalogue_data, rows):
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "catalogue.json"), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(catalogue_data, handle, indent=2, sort_keys=True)
        handle.write("\n")
    with open(os.path.join(folder, "transcripts.jsonl"), "w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")


def write(directory):
    """Write the four fixtures under ``directory`` and return their names."""
    clean = transcripts()
    _write(os.path.join(directory, "clean"), catalogue(), clean)
    _write(os.path.join(directory, "wrong-source"), catalogue(stale=True), transcripts(stale=True))
    _write(os.path.join(directory, "tiny"), catalogue(economics=False), clean[:30])
    _write(os.path.join(directory, "no-economics"), catalogue(economics=False), clean)
    return ["clean", "wrong-source", "tiny", "no-economics"]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: python -m examples.pilot.fixtures DIR", file=sys.stderr)
        return 2
    for name in write(argv[0]):
        print(os.path.join(argv[0], name))
    return 0


if __name__ == "__main__":
    sys.exit(main())
