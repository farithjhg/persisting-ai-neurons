"""The partner's catalogue and answered transcripts, validated before anything is replayed.

Every problem names a line and a field, never the value: transcripts hold customer text, so no error message may
echo it. Subjects and record ids must be pseudonymous; an email address, phone number or card number in either is
rejected. Validation writes nothing to disk: the catalogue is tried against an in-memory trust core."""

import json
import math
from datetime import datetime

from neurons.graph import Graph
from neurons.privacy import mask
from neurons.trust import TrustBrain, TrustError, dispatch

REQUIRED = ("id", "at", "subject", "question", "model_answer")
OPTIONAL = ("context", "key", "outcome", "verified", "truth", "usage")
OUTCOMES = ("accept", "reject")
USAGE = ("input_tokens", "output_tokens")
SECTIONS = ("keys", "documents", "seed", "sources", "thresholds", "economics")
THRESHOLDS = {"min_labelled": 150, "max_wrong_upper": 0.02, "min_automatic_share": 0.5}
ECONOMICS = ("cost_per_model_call", "monthly_questions", "monthly_hosting", "review_hours", "hourly_rate")
SEED_SUBJECT = "tenant-seed"


class InputError(Exception):
    """The inputs cannot be replayed. ``problems`` are content-free: a line or section and a field name."""

    def __init__(self, problems):
        super().__init__(f"{len(problems)} problem(s) in the inputs")
        self.problems = list(problems)


def _number(value):
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:  # an integer too large for a float
        return False


def _floatable(value):
    """True when every number inside ``value`` converts to a finite float, as the trust core needs."""
    if isinstance(value, dict):
        return all(_floatable(item) for item in value.values())
    if isinstance(value, list):
        return all(_floatable(item) for item in value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return _number(value)
    return True


def parse_time(value):
    """Unix seconds, or ISO 8601 with a UTC offset (``Z`` or ``+00:00``), as float seconds; None if invalid."""
    if _number(value) and value >= 0:
        return float(value)  # _number has already refused integers too large for a float
    if isinstance(value, str):
        try:
            moment = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if moment.tzinfo is not None and moment.utcoffset().total_seconds() == 0:
            return moment.timestamp()
    return None


def _personal(text):
    return mask(text) != text


def _text(value, limit):
    return isinstance(value, str) and value.strip() != "" and len(value) <= limit


def _json(path, label):
    try:
        with open(path, encoding="utf-8-sig") as handle:  # a byte-order mark, as spreadsheet exports write, is fine
            return json.load(handle)
    except OSError:
        raise InputError([f"{label}: cannot be read"]) from None
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise InputError([f"{label}: not valid JSON"]) from None


def read_catalogue(path):
    """The catalogue, checked by declaring it into a scratch in-memory trust core, with defaults filled in."""
    raw = _json(path, "catalogue")
    if not isinstance(raw, dict):
        raise InputError(["catalogue: not a JSON object"])
    problems = [f"catalogue: unknown section {name}" for name in sorted(raw) if name not in SECTIONS]
    brain = TrustBrain(Graph(clock=lambda: 0.0))
    keys = raw.get("keys")
    if not isinstance(keys, dict) or not keys:
        problems.append("catalogue: keys: missing or empty")
        keys = {}
    for name, spec in keys.items():
        if not isinstance(spec, dict):
            problems.append(f"catalogue: keys.{name}: not an object")
            continue
        try:
            dispatch(brain, "keys", dict(spec, key=name), role="admin")
        except TrustError as error:
            problems.append(f"catalogue: keys.{name}: refused by the trust core ({error.code})")
    declared = {name: spec for name, spec in keys.items() if brain.graph.node("trust:key:" + name) is not None}

    documents = raw.get("documents", [])
    if not isinstance(documents, list):
        problems.append("catalogue: documents: not a list")
        documents = []
    for index, document in enumerate(documents):
        try:
            if not isinstance(document, dict):
                raise TrustError()
            dispatch(brain, "documents", document, role="admin")
        except TrustError as error:
            problems.append(f"catalogue: documents[{index}]: refused by the trust core ({error.code})")

    seed = raw.get("seed", [])
    if not isinstance(seed, list):
        problems.append("catalogue: seed: not a list")
        seed = []
    for index, claim in enumerate(seed):
        if (not isinstance(claim, dict) or set(claim) != {"key", "conditions", "answer"}
                or not isinstance(claim["key"], str) or claim["key"] not in declared):
            problems.append(f"catalogue: seed[{index}]: needs key (a declared key), conditions and answer")
            continue
        try:
            dispatch(brain, "capture", {"key": claim["key"], "conditions": claim["conditions"],
                                        "answer": claim["answer"], "origin": "seed", "subject": SEED_SUBJECT,
                                        "event_id": f"seed:{index}"}, role="caller")
        except TrustError as error:
            problems.append(f"catalogue: seed[{index}]: refused by the trust core ({error.code})")

    sources = raw.get("sources", {})
    if not isinstance(sources, dict):
        problems.append("catalogue: sources: not an object")
        sources = {}
    clean_sources = {}
    for name, entries in sources.items():
        spec = declared.get(name)
        if spec is None or not spec.get("connector"):
            problems.append(f"catalogue: sources.{name}: not a declared key with a connector")
            continue
        if not isinstance(entries, list):
            problems.append(f"catalogue: sources.{name}: not a list")
            continue
        clean_sources[name] = []
        for index, entry in enumerate(entries):
            at = parse_time(entry.get("at", 0)) if isinstance(entry, dict) else None
            if (not isinstance(entry, dict) or set(entry) - {"conditions", "value", "at"}
                    or not isinstance(entry.get("conditions"), dict) or not _floatable(entry)
                    or set(entry["conditions"]) != set(spec["fields"]) or "value" not in entry or at is None):
                problems.append(f"catalogue: sources.{name}[{index}]: needs conditions (the key's fields), value "
                                "and an optional at")
                continue
            clean_sources[name].append({"conditions": entry["conditions"], "value": entry["value"], "at": at})

    thresholds = dict(THRESHOLDS)
    given = raw.get("thresholds", {})
    if not isinstance(given, dict):
        problems.append("catalogue: thresholds: not an object")
        given = {}
    for name, value in given.items():
        valid = (name == "min_labelled" and isinstance(value, int) and not isinstance(value, bool) and value >= 1
                 or name == "max_wrong_upper" and _number(value) and 0 < value < 1
                 or name == "min_automatic_share" and _number(value) and 0 <= value <= 1)
        if not valid:
            problems.append(f"catalogue: thresholds.{name}: unknown or out of range")
        else:
            thresholds[name] = value

    economics = raw.get("economics")
    if economics is not None:
        if (not isinstance(economics, dict) or set(economics) != set(ECONOMICS)
                or not all(_number(economics[name]) and economics[name] >= 0 for name in ECONOMICS)):
            problems.append("catalogue: economics: needs " + ", ".join(ECONOMICS) + " as non-negative numbers")
            economics = None
        else:
            economics = {name: float(economics[name]) for name in ECONOMICS}

    if problems:
        raise InputError(problems)
    return {"keys": keys, "documents": documents, "seed": seed, "sources": clean_sources,
            "thresholds": thresholds, "economics": economics}


def _record_problems(line, row):
    if not isinstance(row, dict):
        return [f"line {line}: not a JSON object"]
    problems = [f"line {line}: {name}: missing" for name in REQUIRED if name not in row]
    if set(row) - set(REQUIRED) - set(OPTIONAL):
        problems.append(f"line {line}: unknown field")
    checks = {
        "id": lambda v: _text(v, 200),
        "subject": lambda v: _text(v, 200),
        "question": lambda v: _text(v, 2000),
        "at": lambda v: parse_time(v) is not None,
        "model_answer": lambda v: v is not None and _floatable(v),
        "truth": _floatable,
        "context": lambda v: isinstance(v, dict) and all(isinstance(k, str) for k in v) and _floatable(v),
        "key": lambda v: _text(v, 200),
        "outcome": lambda v: v is None or v in OUTCOMES,
        "verified": lambda v: isinstance(v, bool),
        "usage": lambda v: isinstance(v, dict) and set(v) <= set(USAGE) and all(
            isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in v.values()),
    }
    for name, valid in checks.items():
        if name in row and not valid(row[name]):
            problems.append(f"line {line}: {name}: invalid")
    for name in ("id", "subject"):
        if isinstance(row.get(name), str) and _personal(row[name]):
            problems.append(f"line {line}: {name}: personal data (use a pseudonymous identifier)")
    return problems


def read_transcripts(path):
    """Answered questions in time order (file order breaks ties). Raises InputError listing every bad line."""
    try:
        with open(path, encoding="utf-8-sig", newline="") as handle:
            # Split on line feeds only: JSON strings may hold U+2028, U+2029 or U+0085, which splitlines() would
            # treat as line ends, rejecting a valid record and shifting every later line number.
            lines = [line[:-1] if line.endswith("\r") else line for line in handle.read().split("\n")]
    except OSError:
        raise InputError(["transcripts: cannot be read"]) from None
    except UnicodeDecodeError:
        raise InputError(["transcripts: not UTF-8"]) from None
    problems, records, seen = [], [], set()
    for line, text in enumerate(lines, start=1):
        if not text.strip():
            continue
        try:
            row = json.loads(text)
        except (ValueError, RecursionError):
            problems.append(f"line {line}: not valid JSON")
            continue
        found = _record_problems(line, row)
        if not found and row["id"] in seen:
            found = [f"line {line}: id: duplicate"]
        if found:
            problems.extend(found)
            continue
        seen.add(row["id"])
        records.append(dict(row, at=parse_time(row["at"]), context=row.get("context") or {}, line=line))
    if not records and not problems:
        problems.append("transcripts: no records")
    if problems:
        raise InputError(problems)
    return sorted(records, key=lambda record: (record["at"], record["line"]))


def summary(catalogue, records):
    """Counts for the check command: no content."""
    return {"records": len(records), "keys": len(catalogue["keys"]),
            "labelled": sum(record.get("truth") is not None for record in records),
            "outcomes": sum(record.get("outcome") is not None for record in records),
            "verified": sum(record.get("verified") is True for record in records),
            "sources": sum(len(entries) for entries in catalogue["sources"].values()),
            "seed_claims": len(catalogue["seed"]), "economics": catalogue["economics"] is not None}
