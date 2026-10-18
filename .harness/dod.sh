#!/usr/bin/env bash
# Definition of Done (T7): the admin API with fact reads, per brain, over HTTP; library 0.3.0; client 0.3.0.
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
BASE=f8b67d9
BASE_TESTS=463
VERSION=0.3.0
fail() { echo "DOD FAIL: $*"; exit 1; }
REPO=$(pwd)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# 0. Every base test still exists; the graph, the store, masking, the waiter and the protected files are unchanged.
for f in $(git ls-tree -r --name-only "$BASE" tests/ | grep '\.py$'); do
  [ -f "$f" ] || fail "base test file removed: $f"
  for t in $(git show "$BASE:$f" | grep -oE '^\s+def (test_[A-Za-z0-9_]+)' | awk '{print $2}'); do
    grep -q "def $t\b" "$f" || fail "base test removed or renamed: $f::$t"
  done
done
changed=$(git diff --name-only "$BASE" -- neurons/graph.py neurons/store.py neurons/privacy.py \
          waiter_brain simulate.py demo.py .claude requirements.txt)
[ -z "$changed" ] || fail "protected files changed (the admin API uses the graph's public API only): $changed"
for f in neurons/graph.py neurons/store.py neurons/privacy.py; do
  git diff --quiet "$BASE" -- "$f" || fail "$f is not byte-identical to Base"
done

# 1. The library, the server and their tests import only the standard library.
python3 -I - <<'PY' || exit 1
import ast, glob, sys
std = set(sys.stdlib_module_names)
bad = []
for pattern, ok in (("neurons/*.py", {"neurons"}), ("tests/brain/*.py", {"neurons", "brain"}),
                    ("tests/server/*.py", {"neurons", "server", "brain"})):
    for f in glob.glob(pattern):
        for n in ast.walk(ast.parse(open(f, encoding="utf-8").read())):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                   [n.module] if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module else []
            bad += [f"{f}: {m}" for m in mods if m.split(".")[0] not in std | ok]
if bad:
    print("DOD FAIL: non-standard imports:", bad); sys.exit(1)
PY

# 2. AC1-AC4 in process: the admin token, facts, constraints, signals, ownership, errors, logs, a restart.
python3 -I - <<'PY' || exit 1
import http.client, json, logging, os, sys, tempfile, threading, urllib.parse
sys.path.insert(0, os.getcwd())
problems = []
def check(ok, msg):
    if not ok:
        problems.append(msg)
try:
    import neurons
    from neurons import EpisodeBrain, open_brain
    from neurons.server import make_server
except Exception as exc:
    print(f"DOD FAIL: import: {exc!r}"); sys.exit(1)
for name in ("constraints", "signals"):
    check(name in neurons.__all__ and hasattr(neurons, name), f"neurons.{name} is not public")
check(neurons.__version__ == "0.3.0", f"neurons.__version__ is {neurons.__version__}")

BRAIN = "dod-brain-token-4f9a"
ADMIN = "dod-admin-token-91c3"
lines = []
class Grab(logging.Handler):
    def emit(self, record):
        lines.append(record.getMessage())
log = logging.getLogger("neurons.server")
log.addHandler(Grab()); log.setLevel(logging.INFO)

def start(g, token, admin, lock_timeout=0.3):
    try:
        srv = make_server(g, token, "cafe", host="127.0.0.1", port=0, lock_timeout=lock_timeout, admin_token=admin)
    except TypeError as exc:
        print(f"DOD FAIL: make_server takes no admin_token: {exc}"); sys.exit(1)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv

requests_made = 0
def req(srv, method, path, body=None, token=BRAIN, headers=None):
    global requests_made
    requests_made += 1
    c = http.client.HTTPConnection(*srv.server_address[:2], timeout=10)
    h = dict(headers or {})
    if token is not None:
        h["Authorization"] = f"Bearer {token}"
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        h["Content-Type"] = "application/json"
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    text = r.read().decode()
    c.close()
    try:
        payload = json.loads(text) if text else None
    except ValueError:
        payload = text
    return r.status, payload, {k.lower(): v for k, v in r.getheaders()}

def err(res, status, code, what):
    s, p, _ = res
    ok = s == status and isinstance(p, dict) and p.get("code") == code and isinstance(p.get("error"), str)
    check(ok, f"{what}: expected {status} {code}, got {s} {p}")

def q(s):
    return urllib.parse.quote(s, safe="")

d = tempfile.mkdtemp()
g = open_brain(d, durable=False)
B = "/v1/brains/cafe"
A = f"{B}/admin"
try:
    # AC1: no admin token configured -> 403 on admin routes, the episode routes still served.
    off = start(open_brain(tempfile.mkdtemp(), durable=False), BRAIN, None)
    err(req(off, "GET", f"{A}/facts", token=ADMIN), 403, "forbidden", "admin route with no admin token configured")
    err(req(off, "PUT", f"{A}/facts/x", body={"type": "t"}, token=BRAIN), 403, "forbidden",
        "admin route with the brain token, no admin token configured")
    s, p, _ = req(off, "GET", B, token=BRAIN)
    check(s == 200, f"the episode API serves without an admin token: {s} {p}")
    off.shutdown(); off.server_close()

    srv = start(g, BRAIN, ADMIN)
    err(req(srv, "GET", f"{A}/facts", token=BRAIN), 401, "unauthorized", "admin route with the brain token")
    err(req(srv, "GET", f"{A}/facts", token=None), 401, "unauthorized", "admin route without a token")
    err(req(srv, "GET", B, token=ADMIN), 401, "unauthorized", "episode route with the admin token")
    err(req(srv, "GET", "/v1/health", token=ADMIN), 401, "unauthorized", "health with the admin token")
    err(req(srv, "POST", f"{B}/episodes", body={"kind": "visit"}, token=ADMIN), 401, "unauthorized",
        "open with the admin token")
    s, p, _ = req(srv, "GET", f"{A}/facts", token=ADMIN)
    check(s == 200 and isinstance(p, dict) and p.get("facts") == [] and p.get("total") == 0, f"empty facts: {s} {p}")

    # AC2: facts and synapses declared, replaced, listed, read, refused.
    FACTS = (("cafe:main", "cafe"), ("cake:carrot", "cake"), ("drink:flat_white", "drink"), ("drink:espresso", "drink"),
             ("drink:oat_latte", "drink"), ("ingredient:milk", "ingredient"), ("allergen:dairy", "allergen"))
    for nid, typ in FACTS:
        s, p, _ = req(srv, "PUT", f"{A}/facts/{q(nid)}", body={"type": typ, "props": {"name": nid}}, token=ADMIN)
        check(s == 201 and isinstance(p, dict) and p.get("id") == nid and p.get("type") == typ
              and p.get("layer") == "fact" and p.get("props") == {"name": nid}, f"declare {nid}: {s} {p}")
    s, p, _ = req(srv, "PUT", f"{A}/facts/{q('drink:espresso')}", body={"type": "drink", "props": {"price": 2}},
                  token=ADMIN)
    check(s == 200 and isinstance(p, dict) and p.get("props") == {"price": 2}, f"redeclare replaces props: {s} {p}")
    err(req(srv, "PUT", f"{A}/facts/{q('drink:espresso')}", body={"type": "cake"}, token=ADMIN), 409, "conflict",
        "redeclare with another type")
    err(req(srv, "PUT", f"{A}/facts/{q('drink:tea')}", body={"type": "drink", "zzz": 1}, token=ADMIN), 400,
        "bad_request", "declare with an unknown field")
    err(req(srv, "PUT", f"{A}/facts/{q('drink:tea')}", body={}, token=ADMIN), 400, "bad_request",
        "declare without a type")
    err(req(srv, "PUT", f"{A}/facts/{q('drink:tea')}", body={"type": "drink"}, token=ADMIN,
            headers={"Idempotency-Key": "k-1"}), 400, "bad_request", "an Idempotency-Key on an admin route")
    SYNAPSES = (("drink:flat_white", "contains", "ingredient:milk", None),
                ("ingredient:milk", "has_allergen", "allergen:dairy", None),
                ("cake:carrot", "pairs_with", "drink:flat_white", 1.0),
                ("cake:carrot", "pairs_with", "drink:espresso", 0.7),
                ("cake:carrot", "pairs_with", "drink:oat_latte", 0.6))
    for src, rel, dst, w in SYNAPSES:
        body = {} if w is None else {"weight": w}
        s, p, _ = req(srv, "PUT", f"{A}/facts/{q(src)}/synapses/{q(rel)}/{q(dst)}", body=body, token=ADMIN)
        check(s == 201 and isinstance(p, dict) and (p.get("src"), p.get("rel"), p.get("dst")) == (src, rel, dst)
              and p.get("layer") == "fact" and p.get("weight") == (1.0 if w is None else w),
              f"declare synapse {src} -{rel}-> {dst}: {s} {p}")
    s, p, _ = req(srv, "PUT", f"{A}/facts/{q('cake:carrot')}/synapses/pairs_with/{q('drink:oat_latte')}",
                  body={"weight": 0.6, "props": {"by": "sommelier"}}, token=ADMIN)
    check(s == 200 and isinstance(p, dict) and p.get("props") == {"by": "sommelier"}, f"redeclare synapse: {s} {p}")
    n0 = g.log.count
    err(req(srv, "PUT", f"{A}/facts/{q('cake:carrot')}/synapses/pairs_with/{q('drink:gone')}", body={}, token=ADMIN),
        422, "unknown_neuron", "a synapse to a missing neuron")
    err(req(srv, "PUT", f"{A}/facts/{q('cake:carrot')}/synapses/pairs_with/{q('drink:espresso')}",
            body={"weight": "x"}, token=ADMIN), 400, "bad_request", "a synapse with a weight that isn't a number")
    err(req(srv, "DELETE", f"{A}/facts/{q('ingredient:milk')}", token=ADMIN), 409, "referenced",
        "deleting a fact that still has synapses")
    err(req(srv, "DELETE", f"{A}/facts/{q('allergen:dairy')}?cascade=true", token=ADMIN), 409, "protected",
        "deleting an allergen still linked to food")
    check(g.log.count == n0, "a refused admin write wrote to the event log")

    s, p, _ = req(srv, "GET", f"{A}/facts?type=drink", token=ADMIN)
    check(s == 200 and isinstance(p, dict) and [f.get("id") for f in p.get("facts", [])] ==
          ["drink:espresso", "drink:flat_white", "drink:oat_latte"] and p.get("total") == 3, f"facts by type: {s} {p}")
    s, p, _ = req(srv, "GET", f"{A}/facts?type=drink&limit=1", token=ADMIN)
    check(s == 200 and isinstance(p, dict) and len(p.get("facts", [])) == 1 and p.get("total") == 3,
          f"facts with a limit: {s} {p}")
    s, p, _ = req(srv, "GET", f"{A}/facts", token=ADMIN)
    check(s == 200 and isinstance(p, dict) and p.get("total", 0) >= 7, f"all facts: {s} {p}")
    err(req(srv, "GET", f"{A}/facts?type=drink&zzz=1", token=ADMIN), 400, "bad_request", "an unknown facts filter")
    s, p, _ = req(srv, "GET", f"{A}/facts/{q('cake:carrot')}", token=ADMIN)
    out = p.get("out", []) if isinstance(p, dict) else []
    priors = {e.get("dst"): e.get("weight") for e in out if e.get("rel") == "pairs_with"}
    check(s == 200 and isinstance(p, dict) and p.get("type") == "cake" and p.get("in") == []
          and priors == {"drink:flat_white": 1.0, "drink:espresso": 0.7, "drink:oat_latte": 0.6},
          f"read a fact with its synapses: {s} {p}")
    s, p, _ = req(srv, "GET", f"{A}/facts/{q('ingredient:milk')}", token=ADMIN)
    check(s == 200 and isinstance(p, dict) and [e.get("src") for e in p.get("in", [])] == ["drink:flat_white"]
          and [e.get("dst") for e in p.get("out", [])] == ["allergen:dairy"], f"synapses in both directions: {s} {p}")
    err(req(srv, "GET", f"{A}/facts/{q('drink:gone')}", token=ADMIN), 404, "not_found", "read a missing fact")

    # AC3: constraints and signals in the constraint/v1 form, with ownership.
    RULE = {"shape": "path", "expect": "absent", "paths": [["contains", "has_allergen"]], "record": "declares_allergy",
            "owner": "usecase:cafe", "engine": "constraint/v1",
            "on_fail": {"suggest": "drop", "act": "refuse_with_alternative", "recheck": "cancel"}}
    s, p, _ = req(srv, "PUT", f"{A}/constraints/{q('constraint:allergens')}", body=RULE, token=ADMIN)
    check(s == 201 and isinstance(p, dict) and p.get("id") == "constraint:allergens" and p.get("enforced") is True
          and all(p.get(k) == v for k, v in RULE.items()), f"declare the allergen rule: {s} {p}")
    MEMBERS = {"shape": "membership", "values": "subject.category", "allowed": ["drink", "cake"], "expect": "in",
               "owner": "tenant:r1", "engine": "constraint/v1", "on_fail": "drop"}
    s, p, _ = req(srv, "PUT", f"{A}/constraints/{q('constraint:categories')}", body=MEMBERS, token=ADMIN)
    check(s == 201 and isinstance(p, dict) and p.get("enforced") is False
          and all(p.get(k) == v for k, v in MEMBERS.items()), f"declare an unenforced kind: {s} {p}")
    n0 = g.log.count
    err(req(srv, "PUT", f"{A}/constraints/{q('constraint:x')}", body=dict(RULE, shape="regex"), token=ADMIN), 400,
        "bad_request", "an unknown shape")
    err(req(srv, "PUT", f"{A}/constraints/{q('constraint:x')}", body=dict(RULE, expect="never"), token=ADMIN), 400,
        "bad_request", "a bad expect")
    err(req(srv, "PUT", f"{A}/constraints/{q('constraint:x')}", body={k: v for k, v in RULE.items() if k != "owner"},
            token=ADMIN), 400, "bad_request", "a constraint without an owner")
    err(req(srv, "PUT", f"{A}/constraints/{q('constraint:x')}", body=dict(RULE, owner="nobody"), token=ADMIN), 400,
        "bad_request", "a bad owner")
    err(req(srv, "PUT", f"{A}/constraints/{q('constraint:x')}", body=dict(RULE, on_fail={"suggest": "explode"}),
            token=ADMIN), 400, "bad_request", "a bad on_fail outcome")
    err(req(srv, "PUT", f"{A}/constraints/{q('constraint:x')}", body=dict(RULE, on_fail=3), token=ADMIN), 400,
        "bad_request", "a mistyped on_fail")
    err(req(srv, "PUT", f"{A}/constraints/{q('constraint:allergens')}", body=dict(RULE, owner="tenant:r1"),
            token=ADMIN), 403, "not_owner", "a tenant replacing the use case's rule")
    err(req(srv, "DELETE", f"{A}/constraints/{q('constraint:allergens')}?owner=tenant:r1", token=ADMIN), 403,
        "not_owner", "a tenant deleting the use case's rule")
    err(req(srv, "DELETE", f"{A}/constraints/{q('constraint:allergens')}", token=ADMIN), 400, "bad_request",
        "a delete without an owner")
    check(g.log.count == n0, "a refused constraint write wrote to the event log")
    s, p, _ = req(srv, "GET", f"{A}/constraints", token=ADMIN)
    check(s == 200 and isinstance(p, dict) and [c.get("id") for c in p.get("constraints", [])] ==
          ["constraint:allergens", "constraint:categories"]
          and [c.get("enforced") for c in p.get("constraints", [])] == [True, False]
          and p["constraints"][0].get("owner") == "usecase:cafe", f"list constraints: {s} {p}")
    s, p, _ = req(srv, "GET", f"{A}/constraints/{q('constraint:allergens')}", token=ADMIN)
    check(s == 200 and isinstance(p, dict) and p.get("on_fail") == RULE["on_fail"], f"read a constraint: {s} {p}")
    s, p, _ = req(srv, "DELETE", f"{A}/constraints/{q('constraint:categories')}?owner=tenant:r1", token=ADMIN)
    check(s == 200 and isinstance(p, dict) and p.get("existed") is True, f"a tenant deletes its own rule: {s} {p}")
    s, p, _ = req(srv, "DELETE", f"{A}/constraints/{q('constraint:categories')}?owner=tenant:r1", token=ADMIN)
    check(s == 200 and isinstance(p, dict) and p.get("existed") is False, f"deleting again is idempotent: {s} {p}")

    SIGNALS = (("signal:pairs", {"on": "accepted", "relation": "pairs_with", "delta": 0.5}),
               ("signal:declined", {"on": "rejected", "relation": "pairs_with", "delta": -0.3}),
               ("signal:ordered", {"on": "committed", "relation": "popular", "delta": 0.1, "src": "cafe:main"}))
    for sid, body in SIGNALS:
        s, p, _ = req(srv, "PUT", f"{A}/signals/{q(sid)}", body=body, token=ADMIN)
        check(s == 201 and isinstance(p, dict) and p.get("id") == sid and p.get("on") == body["on"]
              and p.get("src") == body.get("src"), f"declare {sid}: {s} {p}")
    n0 = g.log.count
    err(req(srv, "PUT", f"{A}/signals/{q('signal:x')}", body={"on": "committed", "relation": "r", "delta": 1,
                                                              "src": "cafe:gone"}, token=ADMIN),
        422, "unknown_neuron", "a committed signal with a missing src")
    err(req(srv, "PUT", f"{A}/signals/{q('signal:x')}", body={"on": "sometimes", "relation": "r", "delta": 1},
            token=ADMIN), 400, "bad_request", "a bad on")
    err(req(srv, "PUT", f"{A}/signals/{q('signal:x')}", body={"on": "accepted", "relation": "r", "delta": 0},
            token=ADMIN), 400, "bad_request", "a zero delta")
    check(g.log.count == n0, "a refused signal write wrote to the event log")
    s, p, _ = req(srv, "GET", f"{A}/signals", token=ADMIN)
    check(s == 200 and isinstance(p, dict) and [x.get("id") for x in p.get("signals", [])] ==
          ["signal:declined", "signal:ordered", "signal:pairs"], f"list signals: {s} {p}")

    # A visit over HTTP on what was declared over HTTP: candidates and priors from the fact read.
    DRINKS = [{"item": item, "prior": prior} for item, prior in priors.items()]
    s, p, _ = req(srv, "POST", f"{B}/episodes", body={"kind": "visit", "context": {"table": "4"}})
    ep = p.get("id") if isinstance(p, dict) else "visit:0001"
    E = f"{B}/episodes/{ep}"
    check(s == 201, f"open: {s} {p}")
    s, p, _ = req(srv, "POST", f"{E}/record", body={"kind": "declares_allergy", "mentions": ["allergen:dairy"]})
    check(s == 200, f"record: {s} {p}")
    s, p, _ = req(srv, "POST", f"{E}/suggest", body={"need": "drink", "candidates": DRINKS, "for": "cake:carrot"})
    check(s == 200 and isinstance(p, dict) and (p.get("winner") or {}).get("item") == "drink:espresso"
          and [v.get("item") for v in p.get("vetoed", [])] == ["drink:flat_white"]
          and "constraint:allergens" in (p.get("vetoed") or [{}])[0].get("reason", ""), f"suggest: {s} {p}")
    s, p, _ = req(srv, "POST", f"{E}/commit", body={"item": "drink:flat_white"})
    err((s, p, _), 409, "vetoed", "the HTTP-declared rule vetoes a commit")
    s, p, _ = req(srv, "POST", f"{E}/commit", body={"item": "drink:espresso"})
    check(s == 200, f"commit: {s} {p}")
    s, p, _ = req(srv, "POST", f"{E}/close", body={"outcome": "paid"})
    taught = sorted(f"{x.get('src')} -{x.get('relation')}-> {x.get('dst')}" for x in (p or {}).get("learned", []))
    check(s == 200 and taught == ["cafe:main -popular-> drink:espresso", "cake:carrot -pairs_with-> drink:espresso"],
          f"close learns from HTTP-declared signals: {s} {p}")
    err(req(srv, "DELETE", f"{A}/facts/{q('drink:espresso')}", token=ADMIN), 409, "referenced",
        "deleting a fact the close learned a synapse into, without cascade")

    # Back-pressure and the delete of a signal.
    g.lock.acquire()
    try:
        res = req(srv, "PUT", f"{A}/facts/{q('drink:tea')}", body={"type": "drink"}, token=ADMIN)
    finally:
        g.lock.release()
    err(res, 503, "busy", "an admin write that can't take the brain's lock")
    check("retry-after" in res[2], f"503 without Retry-After: {res[2]}")
    check(g.node("drink:tea") is None, "a 503 wrote the fact anyway")
    s, p, _ = req(srv, "DELETE", f"{A}/signals/{q('signal:declined')}", token=ADMIN)
    check(s == 200 and isinstance(p, dict) and p.get("existed") is True, f"delete a signal: {s} {p}")
    err(req(srv, "POST", f"{A}/facts", body={"id": "x", "type": "t"}, token=ADMIN), 404, "not_found",
        "POST on the facts collection isn't a route")
    srv.shutdown(); srv.server_close()

    # AC1/AC4: one JSON line per request, admin ops named, no token, prop value or body in any line.
    check(len(lines) == requests_made, f"{len(lines)} log lines for {requests_made} requests")
    admin_ops = 0
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            problems.append(f"a log line isn't JSON: {line[:120]}"); continue
        missing = {"brain", "episode", "op", "status", "ms", "replayed"} - set(rec)
        check(not missing, f"a log line misses {sorted(missing)}: {line[:160]}")
        if str(rec.get("op", "")).startswith("admin."):
            admin_ops += 1
        for secret in (BRAIN, ADMIN, "sommelier", "declares_allergy", "constraint/v1"):
            check(secret not in line, f"a log line carries {secret[:12]!r}: {line[:160]}")
    check(admin_ops >= 40, f"only {admin_ops} log lines name an admin op")
finally:
    g.log.close()

# A restart sees what was declared over HTTP, through the public API.
g = open_brain(d, durable=False)
try:
    rules = neurons.constraints(g)
    check([c.get("id") for c in rules] == ["constraint:allergens"] and rules[0].get("enforced") is True
          and rules[0].get("owner") == "usecase:cafe" and rules[0].get("on_fail") == RULE["on_fail"],
          f"constraints after a restart: {rules}")
    check([x.get("id") for x in neurons.signals(g)] == ["signal:ordered", "signal:pairs"],
          f"signals after a restart: {neurons.signals(g)}")
    check(g.node("drink:espresso") is not None and g.node("drink:espresso").props == {"price": 2},
          "the replaced props after a restart")
    check(g.edge("cake:carrot", "pairs_with", "drink:oat_latte", "fact").props == {"by": "sommelier"},
          "the synapse props after a restart")
    check(EpisodeBrain(g).episode(ep)["status"] == "closed", "the episode after a restart")
finally:
    g.log.close()
if problems:
    print("DOD FAIL (server):\n  " + "\n  ".join(dict.fromkeys(problems))); sys.exit(1)
PY

# 3. AC1: the CLI takes the admin token from the environment only, and declarations survive its SIGTERM.
python3 -I - "$WORK" <<'PY' || exit 1
import http.client, json, os, signal, subprocess, sys, tempfile, urllib.parse
repo = os.getcwd()
sys.path.insert(0, repo)
problems = []
d = tempfile.mkdtemp(dir=sys.argv[1])
env = dict(os.environ, NEURONS_BRAIN_TOKEN="cli-brain", NEURONS_ADMIN_TOKEN="cli-admin", PYTHONPATH=repo)
bad = subprocess.run([sys.executable, "-m", "neurons.server", "--brain", d, "--port", "0", "--admin-token", "x"],
                     env=env, capture_output=True, text=True, timeout=20)
if bad.returncode == 0:
    problems.append("the CLI accepts an admin token on the command line")
p = subprocess.Popen([sys.executable, "-m", "neurons.server", "--brain", d, "--port", "0"], env=env,
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
try:
    url = json.loads(p.stdout.readline())["listening"]
    parts = urllib.parse.urlsplit(url)
    name = os.path.basename(d)
    c = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10)
    c.request("PUT", f"/v1/brains/{name}/admin/facts/drink%3Atea", body=json.dumps({"type": "drink"}),
              headers={"Authorization": "Bearer cli-admin", "Content-Type": "application/json"})
    r = c.getresponse(); body = json.loads(r.read()); c.close()
    if r.status != 201:
        problems.append(f"declare through the CLI server: {r.status} {body}")
    c = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10)
    c.request("GET", f"/v1/brains/{name}/admin/facts", headers={"Authorization": "Bearer cli-brain"})
    r = c.getresponse(); r.read(); c.close()
    if r.status != 401:
        problems.append(f"the brain token opened the admin API through the CLI: {r.status}")
    p.send_signal(signal.SIGTERM)
    code = p.wait(timeout=10)
    if code != 0:
        problems.append(f"SIGTERM exit code {code}: {p.stderr.read()[-300:]}")
    from neurons import open_brain
    g = open_brain(d, durable=False)
    if g.node("drink:tea") is None:
        problems.append("the fact isn't there after a restart")
    g.log.close()
except Exception as exc:
    problems.append(f"CLI probe crashed: {exc!r}; stderr: {p.stderr.read()[-300:] if p.poll() is not None else ''}")
finally:
    if p.poll() is None:
        p.kill()
if problems:
    print("DOD FAIL (cli):\n  " + "\n  ".join(problems)); sys.exit(1)
PY

# 4. AC4, AC6: the release and the docs.
grep -q "^version = \"$VERSION\"" pyproject.toml || fail "pyproject.toml isn't version $VERSION"
grep -q "^VERSION = \"$VERSION\"" tests/brain/test_packaging.py || fail "test_packaging.py doesn't expect $VERSION"
grep -q "## $VERSION" neurons/CHANGELOG.md || fail "neurons/CHANGELOG.md has no $VERSION section"
grep -q "persisting-ai-neurons@v$VERSION" neurons/README.md || fail "neurons/README.md doesn't install v$VERSION"
for needed in NEURONS_ADMIN_TOKEN "/admin/facts" "/admin/constraints" "/admin/signals" '`not_owner`' '`conflict`' \
              '`referenced`' '`protected`' enforced "usecase:" "tenant:"; do
  grep -qF -- "$needed" neurons/README.md || fail "neurons/README.md doesn't mention $needed"
done
grep -q "Seeding stays in Python" neurons/README.md && fail "neurons/README.md still says seeding stays in Python"
grep -q "0.3.0" docs/BRAIN_SERVER_DESIGN.md || fail "the design's 'Built so far' doesn't name 0.3.0"
grep -qi "admin API" docs/PLATFORM.md || fail "docs/PLATFORM.md has no admin API status"
grep -qi "0.3.0\|admin API" docs/CONSTRAINT_CONTRACT.md || fail "docs/CONSTRAINT_CONTRACT.md's status doesn't say what is built"
grep -q "adminToken" clients/typescript/README.md || fail "the client's README doesn't document adminToken"

# 5. AC5: the TypeScript client: version, admin methods, unit and end-to-end tests, a tarball that installs.
TS=clients/typescript
PKG=$(python3 -I - "$TS" "$VERSION" <<'PY'
import json, re, sys
d, version = sys.argv[1], sys.argv[2]
p = json.load(open(f"{d}/package.json"))
bad = []
if p.get("version") != version:
    bad.append(f"package.json version {p.get('version')} (expected {version})")
if p.get("dependencies"):
    bad.append(f"runtime dependencies: {p['dependencies']}")
for k, v in (p.get("devDependencies") or {}).items():
    if k not in ("typescript", "@types/node") or not re.fullmatch(r"\d+\.\d+\.\d+", v):
        bad.append(f"devDependency {k}@{v} (only typescript and @types/node, pinned exactly)")
if bad:
    print("DOD FAIL (client package): " + "; ".join(bad), file=sys.stderr); sys.exit(1)
print(p["name"])
PY
) || exit 1
[ ! -f "$TS/test/seed_cafe.py" ] || fail "$TS/test/seed_cafe.py still exists: the end-to-end test seeds over HTTP"
grep -q "neurons.server" "$TS/test/e2e.test.ts" || fail "the end-to-end test doesn't start neurons.server"
grep -q "NEURONS_ADMIN_TOKEN" "$TS/test/e2e.test.ts" || fail "the end-to-end test doesn't give the server an admin token"
grep -q "declareConstraint" "$TS/test/e2e.test.ts" || fail "the end-to-end test doesn't declare a constraint over HTTP"
grep -q "adminToken" "$TS/test/client.test.ts" || fail "the unit tests don't cover adminToken"
( cd "$TS" && { [ -d node_modules ] || npm ci --no-audit --no-fund --silent; } ) >"$WORK/npm.log" 2>&1 \
  || fail "npm ci failed: $(tail -3 "$WORK/npm.log")"
( cd "$TS" && npm test ) >"$WORK/test.log" 2>&1 || fail "client tests failed: $(tail -15 "$WORK/test.log")"
grep -qE "^# fail 0" "$WORK/test.log" || fail "client test output has no '# fail 0': $(tail -5 "$WORK/test.log")"
passed=$(grep -oE "^# pass [0-9]+" "$WORK/test.log" | grep -oE "[0-9]+")
[ "${passed:-0}" -ge 32 ] || fail "only ${passed:-0} client tests pass (base 23; expected at least 32)"
TARBALL=$( cd "$TS" && npm pack --silent --pack-destination "$WORK" 2>/dev/null | tail -1 )
[ -f "$WORK/$TARBALL" ] || fail "npm pack produced no tarball"
mkdir -p "$WORK/app" && ( cd "$WORK/app" && npm init -y >/dev/null && \
  npm install --offline --no-audit --no-fund --silent "$WORK/$TARBALL" ) >"$WORK/inst.log" 2>&1 \
  || fail "the tarball doesn't install offline: $(tail -3 "$WORK/inst.log")"
( cd "$WORK/app" && node --input-type=module -e "
  const m = await import('$PKG');
  if (typeof m.BrainClient !== 'function' || typeof m.BrainError !== 'function') throw new Error('missing exports');
  const c = new m.BrainClient({ baseUrl: 'http://127.0.0.1:1', brain: 'b', token: 't', adminToken: 'a' });
  for (const k of ['health','brainInfo','openEpisode','episode','episodes','record','suggest','commit','withdraw','settle','closeEpisode',
                   'facts','fact','declareFact','deleteFact','declareSynapse','deleteSynapse',
                   'constraints','constraint','declareConstraint','deleteConstraint','signals','declareSignal','deleteSignal'])
    if (typeof c[k] !== 'function') throw new Error('BrainClient has no ' + k);
  const bare = new m.BrainClient({ baseUrl: 'http://127.0.0.1:1', brain: 'b', token: 't' });
  let threw = false;
  try { await bare.facts(); } catch (e) { threw = e instanceof TypeError; }
  if (!threw) throw new Error('an admin method without adminToken must throw a TypeError');
" ) >"$WORK/import.log" 2>&1 || fail "the installed tarball doesn't import or lacks the admin methods: $(tail -3 "$WORK/import.log")"

# 6. The suite is green and grown; the waiter's scripts run.
out=$(python3 -m unittest discover -s tests -t tests 2>&1 | tail -3)
echo "$out" | grep -q "^OK" || fail "tests are not green: $out"
n=$(echo "$out" | grep -oE "Ran [0-9]+" | grep -oE "[0-9]+")
[ "${n:-0}" -gt "$BASE_TESTS" ] || fail "the suite didn't grow: ${n:-0} tests (base $BASE_TESTS)"
python3 simulate.py >/dev/null 2>&1 || fail "simulate.py fails"
python3 demo.py >/dev/null 2>&1 || fail "demo.py fails"

echo "DOD PASS"
