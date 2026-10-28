#!/usr/bin/env bash
# Definition of Done: evidence boundaries and hard constraints. Fails on Base bd9c8e1, passes when done.
set -euo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"

fail() { printf 'DOD FAIL: %s\n' "$*" >&2; exit 1; }

if [ -n "${PYTHON:-}" ]; then
  python_bin="$PYTHON"
elif [ -x .venv/Scripts/python.exe ]; then
  python_bin=.venv/Scripts/python.exe
elif [ -x .venv/bin/python ]; then
  python_bin=.venv/bin/python
elif command -v python3 >/dev/null 2>&1; then
  python_bin=python3
else
  python_bin=python
fi
export PYTHONDONTWRITEBYTECODE=1

# 1. Behavioural probes through a real server, independent of the tests the task adds.
"$python_bin" - <<'PY' || exit 1
import hashlib
import hmac
import http.client
import inspect
import json
import os
import shutil
import sys
import tempfile
import threading
import time

sys.path.insert(0, os.getcwd())
from neurons import EpisodeBrain, TrustBrain, declare_constraint, open_brain
from neurons.graph import FACT
from neurons import server as server_module

problems = []
TOKEN, ADMIN, CONNECTOR, VERIFIER = "dod-brain-1", "dod-admin-2", "dod-connector-3", "dod-verifier-4"
KEY = b"dod-report-key-0123456789abcdef-0123456789"
NAME, DAY = "dodbrain", 86400.0
P = f"/v1/brains/{NAME}"

params = inspect.signature(server_module.make_server).parameters
for name in ("connector_token", "verifier_token", "report_key"):
    if name not in params:
        problems.append(f"make_server has no {name} keyword")

directory = tempfile.mkdtemp(prefix="dod-boundaries-")
graph = open_brain(directory, durable=False)
now = [1_000_000.0]
graph.clock = lambda: now[0]
server = None
try:
    kwargs = {k: v for k, v in (("connector_token", CONNECTOR), ("verifier_token", VERIFIER), ("report_key", KEY))
              if k in params}
    server = server_module.make_server(graph, TOKEN, NAME, host="127.0.0.1", port=0, admin_token=ADMIN, **kwargs)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address[:2]

    def call(method, path, body=None, token=TOKEN, sign=None):
        raw = json.dumps(body).encode() if body is not None else b""
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
        if sign is not None:
            key, stamp, rid = sign
            mac = hmac.new(key, f"{method}\n{path}\n{stamp}\n{rid}\n".encode() + raw, hashlib.sha256).hexdigest()
            headers.update({"X-Neurons-Timestamp": str(stamp), "X-Neurons-Request-Id": rid,
                            "X-Neurons-Signature": "v1=" + mac})
        conn = http.client.HTTPConnection(host, port, timeout=10)
        try:
            conn.request(method, path, body=raw or None, headers=headers)
            response = conn.getresponse()
            text = response.read().decode()
            return response.status, (json.loads(text) if text else None)
        finally:
            conn.close()

    call("POST", f"{P}/admin/trust/keys", {"key": "k", "fields": ["x"], "risk": "low", "connector": "orders"},
         token=ADMIN)
    call("POST", f"{P}/admin/trust/documents", {"id": "doc", "revision": "1",
                                                "text": "For x equal to blue the answer is 7."}, token=ADMIN)
    status, claim = call("POST", f"{P}/trust/capture", {"key": "k", "conditions": {"x": "blue"}, "answer": 7,
                                                        "origin": "model", "subject": "me", "event_id": "c"})
    cid = (claim or {}).get("id")
    e1 = {"id": cid, "kind": "E1", "event_id": "g", "subject": "x", "document": "doc",
          "quote": "For x equal to blue the answer is 7.", "conditions": {"x": "blue"}, "answer": 7}
    e2 = {"id": cid, "kind": "E2", "event_id": "r", "subject": "x", "connector": "orders", "value": 7}
    seq = graph.seq
    for body in (e1, e2, dict(e1, kind="E3", event_id="v", verdict="pass", generator="a", verifier="b")):
        status, _ = call("POST", f"{P}/trust/evidence", {k: v for k, v in body.items()
                                                         if body["kind"] != "E3" or k not in ("document", "quote",
                                                                                              "conditions", "answer")})
        if status != 403:
            problems.append(f"brain token submitted {body['kind']}: HTTP {status} (want 403)")
    if graph.seq != seq:
        problems.append("a refused brain-token evidence request wrote to the log")
    status, result = call("POST", f"{P}/trust/verifier/evidence", e1, token=VERIFIER)
    if status != 200 or not (result or {}).get("accepted"):
        problems.append(f"verifier token could not submit E1: HTTP {status} {result}")
    status, _ = call("POST", f"{P}/trust/verifier/evidence", dict(e2, event_id="r2"), token=VERIFIER)
    if status != 403:
        problems.append(f"verifier token submitted E2: HTTP {status} (want 403)")
    status, _ = call("POST", f"{P}/trust/connector/evidence", e2, token=CONNECTOR)
    if status != 200:
        problems.append(f"connector token could not submit E2: HTTP {status}")
    for path, token in ((f"{P}/trust/connector/evidence", TOKEN), (f"{P}/trust/verifier/evidence", CONNECTOR),
                        (f"{P}/trust/evidence", VERIFIER)):
        status, _ = call("POST", path, e2, token=token)
        if status != 401:
            problems.append(f"{path} accepted a token it does not own: HTTP {status} (want 401)")
    accept = {"id": cid, "kind": "E4", "event_id": "a0", "subject": "s0", "outcome": "accept", "weight": 1.0}
    seq = graph.seq
    status, _ = call("POST", f"{P}/trust/evidence", accept)
    if status != 403 or graph.seq != seq:
        problems.append(f"unsigned weight 1.0 was not refused without writing: HTTP {status}")
    stamp = int(time.time())
    status, _ = call("POST", f"{P}/trust/evidence", accept, sign=(KEY, stamp, "req-1"))
    if status != 200:
        problems.append(f"a valid signed report with weight 1.0 was refused: HTTP {status}")
    status, result = call("POST", f"{P}/trust/evidence", dict(accept, event_id="a1"), sign=(KEY, stamp, "req-1"))
    if status != 409 or (result or {}).get("code") != "replayed_request":
        problems.append(f"a replayed request id was not 409 replayed_request: HTTP {status} {result}")
    status, result = call("POST", f"{P}/trust/evidence", dict(accept, event_id="a2"),
                          sign=(b"another-key-0123456789abcdef-0123456789", stamp, "req-2"))
    if status != 401 or (result or {}).get("code") != "bad_signature":
        problems.append(f"a wrong key was not 401 bad_signature: HTTP {status} {result}")
    status, result = call("POST", f"{P}/trust/evidence", dict(accept, event_id="a3"), sign=(KEY, stamp - 301, "req-3"))
    if status != 401 or (result or {}).get("code") != "stale_signature":
        problems.append(f"a stale timestamp was not 401 stale_signature: HTTP {status} {result}")
finally:
    if server is not None:
        server.shutdown()
        server.server_close()
    graph.log.close()
    shutil.rmtree(directory, ignore_errors=True)

# Hard constraints over HTTP: admin-declared key with constraints, answer with an episode.
directory = tempfile.mkdtemp(prefix="dod-constraints-http-")
graph = open_brain(directory, durable=False)
server = None
try:
    for node, kind in (("drink:flat_white", "drink"), ("ingredient:milk", "ingredient"), ("allergen:dairy", "allergen")):
        graph.add_node(node, kind, FACT)
    graph.add_edge("drink:flat_white", "contains", "ingredient:milk", FACT)
    graph.add_edge("ingredient:milk", "has_allergen", "allergen:dairy", FACT)
    declare_constraint(graph, "constraint:allergens", paths=[["contains", "has_allergen"]], record="declares_allergy")
    kwargs = {k: v for k, v in (("connector_token", CONNECTOR), ("verifier_token", VERIFIER), ("report_key", KEY))
              if k in params}
    server = server_module.make_server(graph, TOKEN, NAME, host="127.0.0.1", port=0, admin_token=ADMIN, **kwargs)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address[:2]
    status, _ = call("POST", f"{P}/admin/trust/keys", {"key": "drink.suggest", "fields": ["occasion"], "risk": "high",
                                                       "connector": "menu", "constraints": ["constraint:allergens"],
                                                       "item": "answer"}, token=ADMIN)
    if status != 200:
        problems.append(f"/admin/trust/keys does not take constraints and item: HTTP {status}")
    else:
        setup = []
        status, claim = call("POST", f"{P}/trust/capture", {"key": "drink.suggest", "conditions": {"occasion": "cake"},
                                                            "answer": "drink:flat_white", "origin": "model",
                                                            "subject": "s", "event_id": "hc"})
        setup.append(("capture", status, 200))
        status, _ = call("POST", f"{P}/trust/connector/evidence", {"id": claim["id"], "kind": "E2", "event_id": "hr",
                                                                   "subject": "menu", "connector": "menu",
                                                                   "value": "drink:flat_white"}, token=CONNECTOR)
        setup.append(("connector E2", status, 200))
        status, episode = call("POST", f"{P}/episodes", {"kind": "visit", "subject": "s"})
        setup.append(("open episode", status, 201))
        status, _ = call("POST", f"{P}/episodes/{episode['id']}/record", {"kind": "declares_allergy",
                                                                          "mentions": ["allergen:dairy"]})
        setup.append(("record", status, 200))
        for what, got, want in setup:
            if got != want:
                problems.append(f"HTTP constraint probe setup: {what} answered {got}, want {want}")
        status, result = call("POST", f"{P}/trust/answer", {"subject": "s", "key": "drink.suggest",
                                                             "context": {"occasion": "cake"}, "episode": episode["id"]})
        if (result or {}).get("decision") != "refused":
            problems.append(f"over HTTP a constraint-violating answer was not refused: HTTP {status} {result}")
except Exception as error:
    problems.append(f"HTTP constraint probe failed: {type(error).__name__}: {error}")
finally:
    if server is not None:
        server.shutdown()
        server.server_close()
    graph.log.close()
    shutil.rmtree(directory, ignore_errors=True)

# Hard constraints in answer (library).
directory = tempfile.mkdtemp(prefix="dod-constraints-")
graph = open_brain(directory, durable=False)
try:
    for node, kind in (("drink:flat_white", "drink"), ("drink:espresso", "drink"), ("ingredient:milk", "ingredient"),
                       ("allergen:dairy", "allergen")):
        graph.add_node(node, kind, FACT)
    graph.add_edge("drink:flat_white", "contains", "ingredient:milk", FACT)
    graph.add_edge("ingredient:milk", "has_allergen", "allergen:dairy", FACT)
    declare_constraint(graph, "constraint:allergens", paths=[["contains", "has_allergen"]], record="declares_allergy")
    trust, episodes = TrustBrain(graph), EpisodeBrain(graph)
    try:
        trust.declare_key("drink.suggest", fields=["occasion"], risk="high", connector="menu",
                          constraints=["constraint:allergens"], item="answer")
    except TypeError as error:
        problems.append(f"declare_key does not take constraints and item: {error}")
    else:
        claim = trust.capture("drink.suggest", conditions={"occasion": "cake"}, answer="drink:flat_white",
                              origin="model", subject="s", event_id="c")["id"]
        trust.evidence(claim, kind="E2", event_id="r", subject="menu", connector="menu", value="drink:flat_white")
        ep = episodes.open_episode("visit", subject="s")
        episodes.record(ep, "declares_allergy", mentions=["allergen:dairy"])
        result = trust.answer(subject="s", key="drink.suggest", context={"occasion": "cake"}, episode=ep)
        if result["decision"] != "refused" or result.get("text") is not None:
            problems.append(f"a constraint-violating trusted answer was served: {result['decision']}")
        missing = trust.answer(subject="s", key="drink.suggest", context={"occasion": "cake"})
        if (missing["decision"], missing.get("missing")) != ("clarify", ["episode"]):
            problems.append(f"a record-reading constraint without an episode did not ask for it: {missing['decision']}")
except Exception as error:
    problems.append(f"constraint probe failed: {type(error).__name__}: {error}")
finally:
    graph.log.close()
    shutil.rmtree(directory, ignore_errors=True)

if problems:
    for p in problems:
        print(f"DOD FAIL: {p}", file=sys.stderr)
    sys.exit(1)
print("probes: OK")
PY

# 2. Static checks: standard library core; the trial and the client use the new credentials.
"$python_bin" - <<'PY' || exit 1
import ast
import pathlib
import sys

for path in pathlib.Path("neurons").glob("*.py"):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        modules = []
        if isinstance(node, ast.Import):
            modules = [entry.name for entry in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            modules = [node.module]
        for module in modules:
            if module.split(".")[0] not in sys.stdlib_module_names | {"neurons"}:
                raise SystemExit(f"DOD FAIL: core dependency outside standard library: {path}: {module}")
trial = pathlib.Path("examples/baas_trial/trial.py").read_text(encoding="utf-8")
for needle in ("/trust/connector/evidence", "/trust/verifier/evidence", "X-Neurons-Signature"):
    if needle not in trial:
        raise SystemExit(f"DOD FAIL: the trial does not use {needle}")
client = pathlib.Path("clients/typescript/src/index.ts").read_text(encoding="utf-8")
for needle in ("connectorEvidence", "verifierEvidence", "reportKey", "X-Neurons-Signature", '"refused"'):
    if needle not in client:
        raise SystemExit(f"DOD FAIL: the TypeScript client has no {needle}")
PY

# 3. Acceptance and compatibility tests.
"$python_bin" - <<'PY' || exit 1
import importlib
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(".").resolve()))
sys.path.insert(0, str(pathlib.Path("tests").resolve()))
loader = unittest.TestLoader()
required = {"brain.test_trust_boundaries": 16, "server.test_trust_boundaries": 16}  # least number of test cases
compat = ("brain.test_trust", "brain.test_baas_trial", "brain.test_episodes", "brain.test_knowledge",
          "brain.test_store_lock", "server.test_trust", "server.test_mcp", "server.test_knowledge",
          "server.test_routes", "server.test_auth", "server.test_errors", "server.test_admin_facts",
          "server.test_admin_rules", "server.test_limits", "server.test_durable")
suite = unittest.TestSuite()
for name in tuple(required) + compat:
    try:
        module = importlib.import_module(name)
    except ImportError as error:
        raise SystemExit(f"DOD FAIL: cannot import test module {name}: {error}") from error
    tests = loader.loadTestsFromModule(module)
    if name in required and tests.countTestCases() < required[name]:
        raise SystemExit(f"DOD FAIL: acceptance suite {name} has {tests.countTestCases()} tests, "
                         f"fewer than {required[name]}")
    suite.addTests(tests)
result = unittest.TextTestRunner(verbosity=1).run(suite)
if not result.wasSuccessful() or result.skipped:
    raise SystemExit("DOD FAIL: acceptance or compatibility tests failed or were skipped")
PY

git diff --quiet bd9c8e1 -- tests/brain/test_trust.py || fail 'tests/brain/test_trust.py changed: it must pass unchanged'

npm --prefix clients/typescript test || fail 'TypeScript build or tests'

# 4. Docs.
"$python_bin" - <<'PY' || exit 1
from pathlib import Path

for doc in ("neurons/README.md", "neurons/CHANGELOG.md"):
    text = Path(doc).read_text(encoding="utf-8")
    for phrase in ("NEURONS_CONNECTOR_TOKEN", "NEURONS_VERIFIER_TOKEN", "NEURONS_REPORT_KEY", "refused"):
        if phrase not in text:
            raise SystemExit(f"DOD FAIL: {doc} does not mention {phrase}")
status = Path("docs/BRAIN_AS_A_SERVICE.md").read_text(encoding="utf-8").lower()
for phrase in ("signed report", "connector token", "verifier token", "refused", "not established"):
    if phrase not in status:
        raise SystemExit(f"DOD FAIL: docs/BRAIN_AS_A_SERVICE.md does not mention '{phrase}'")
PY

echo "DOD PASS"
