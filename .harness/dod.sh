#!/usr/bin/env bash
# Definition of Done (T8): the HTTP episode API as a thin wrapper over the library, with a TypeScript client.
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
BASE=3fb351713db6c2c4ca74a1f4cfbb15415258d0d5
BASE_TESTS=390
fail() { echo "DOD FAIL: $*"; exit 1; }
REPO=$(pwd)
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# 0. Every base test still exists; the library's behaviour, the waiter and protected files unchanged.
for f in $(git ls-tree -r --name-only "$BASE" tests/ | grep '\.py$'); do
  [ -f "$f" ] || fail "base test file removed: $f"
  for t in $(git show "$BASE:$f" | grep -oE '^\s+def (test_[A-Za-z0-9_]+)' | awk '{print $2}'); do
    grep -q "def $t\b" "$f" || fail "base test removed or renamed: $f::$t"
  done
done
changed=$(git diff --name-only "$BASE" -- neurons/episodes.py neurons/graph.py neurons/store.py neurons/privacy.py \
          waiter_brain simulate.py demo.py .claude requirements.txt)
[ -z "$changed" ] || fail "protected files changed (the wrapper must add no library behaviour): $changed"
[ -f neurons/server.py ] || fail "neurons/server.py doesn't exist"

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
if not glob.glob("tests/server/test_*.py"):
    bad.append("no tests in tests/server/")
if bad:
    print("DOD FAIL: non-standard imports or missing HTTP tests:", bad); sys.exit(1)
PY

# 2. AC1-AC4 in process: authentication, routes, the error table, idempotency, limits, back-pressure, log lines.
python3 -I - <<'PY' || exit 1
import http.client, json, logging, os, sys, tempfile, threading
sys.path.insert(0, os.getcwd())
problems = []
def check(ok, msg):
    if not ok:
        problems.append(msg)
try:
    from neurons import FACT, EpisodeBrain, declare_constraint, declare_signal, open_brain
    from neurons.server import make_server
except Exception as exc:
    print(f"DOD FAIL: import: {exc!r}"); sys.exit(1)

TOKEN = "dod-secret-token-4f9a"
lines = []
class Grab(logging.Handler):
    def emit(self, record):
        lines.append(record.getMessage())
log = logging.getLogger("neurons.server")
log.addHandler(Grab()); log.setLevel(logging.INFO)

def seed(g):
    for n, t in (("cafe:main", "cafe"), ("cake:carrot", "cake"), ("drink:flat_white", "drink"),
                 ("drink:espresso", "drink"), ("drink:oat_latte", "drink"), ("ingredient:milk", "ingredient"),
                 ("allergen:dairy", "allergen")):
        g.add_node(n, t, FACT)
    g.add_edge("drink:flat_white", "contains", "ingredient:milk", FACT)
    g.add_edge("ingredient:milk", "has_allergen", "allergen:dairy", FACT)
    declare_constraint(g, "constraint:allergens", paths=[["contains", "has_allergen"]], record="declares_allergy")
    declare_signal(g, "signal:pairs", on="accepted", relation="pairs_with", delta=0.5)
    declare_signal(g, "signal:declined", on="rejected", relation="pairs_with", delta=-0.3)

def start(g, token, lock_timeout=0.3):
    srv = make_server(g, token, "cafe", host="127.0.0.1", port=0, lock_timeout=lock_timeout)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv

requests_made = 0
def req(srv, method, path, body=None, token=TOKEN, headers=None, raw=None):
    global requests_made
    requests_made += 1
    c = http.client.HTTPConnection(*srv.server_address[:2], timeout=10)
    h = dict(headers or {})
    if token is not None:
        h["Authorization"] = f"Bearer {token}"
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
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
    return r.status, payload, dict(r.getheaders())

def err(res, status, code, what):
    s, p, _ = res
    ok = s == status and isinstance(p, dict) and p.get("code") == code and isinstance(p.get("error"), str)
    check(ok, f"{what}: expected {status} {code}, got {s} {p}")

d = tempfile.mkdtemp()
g = open_brain(d, durable=False)
seed(g)
try:
    # AC1: no token configured -> 403 everywhere, health included.
    off = start(open_brain(tempfile.mkdtemp(), durable=False), None)
    for path in ("/v1/health", "/v1/brains/cafe", "/v1/brains/cafe/episodes"):
        err(req(off, "GET", path), 403, "forbidden", f"no token configured, GET {path}")
    off.shutdown(); off.server_close()

    srv = start(g, TOKEN)
    B = "/v1/brains/cafe"
    err(req(srv, "GET", "/v1/health", token=None), 401, "unauthorized", "health without a token")
    err(req(srv, "GET", "/v1/health", token="wrong"), 401, "unauthorized", "health with a wrong token")
    err(req(srv, "GET", B, token=None), 401, "unauthorized", "brain without a token")
    s, p, _ = req(srv, "GET", "/v1/health")
    check(s == 200 and p == {"ok": True}, f"health: {s} {p}")
    s, p, _ = req(srv, "GET", B)
    check(s == 200 and isinstance(p, dict), f"GET brain (readiness): {s} {p}")
    err(req(srv, "GET", "/v1/brains/other"), 404, "not_found", "unknown brain")
    err(req(srv, "GET", "/v1/nowhere"), 404, "not_found", "unknown route")

    # AC2: open and its 400s.
    err(req(srv, "POST", f"{B}/episodes", raw=b"{not json"), 400, "bad_request", "invalid JSON")
    err(req(srv, "POST", f"{B}/episodes", body=[1]), 400, "bad_request", "a body that isn't an object")
    err(req(srv, "POST", f"{B}/episodes", body={}), 400, "bad_request", "open without kind")
    err(req(srv, "POST", f"{B}/episodes", body={"kind": 3}), 400, "bad_request", "open with a mistyped kind")
    err(req(srv, "POST", f"{B}/episodes", body={"kind": "visit", "zzz": 1}), 400, "bad_request", "unknown field")
    s, p, _ = req(srv, "POST", f"{B}/episodes", body={"kind": "visit", "context": {"table": "4"}})
    check(s == 201 and isinstance(p, dict) and str(p.get("id", "")).startswith("visit:") and p.get("status") == "open",
          f"open: {s} {p}")
    ep = p.get("id") if isinstance(p, dict) else "visit:0001"
    E = f"{B}/episodes/{ep}"

    s, p, _ = req(srv, "POST", f"{E}/record", body={"kind": "declares_allergy", "data": {"text": "no dairy"},
                                                  "mentions": ["allergen:dairy"]})
    check(s == 200 and isinstance(p, dict) and "record" in p, f"record: {s} {p}")
    n0 = g.log.count
    err(req(srv, "POST", f"{E}/record", body={"kind": "said", "mentions": ["allergen:nope"]}), 422, "unknown_neuron",
        "record mentioning a missing neuron")
    check(g.log.count == n0, "a refused record wrote to the event log")

    DRINKS = [{"item": "drink:flat_white", "prior": 1.0}, {"item": "drink:espresso", "prior": 0.7},
              {"item": "drink:oat_latte", "prior": 0.6}]
    s, p, _ = req(srv, "POST", f"{E}/suggest", body={"need": "drink", "candidates": DRINKS, "for": "cake:carrot"})
    check(s == 200 and isinstance(p, dict) and (p.get("winner") or {}).get("item") == "drink:espresso"
          and any(v.get("item") == "drink:flat_white" for v in p.get("vetoed", [])), f"suggest: {s} {p}")
    n0 = g.log.count
    err(req(srv, "POST", f"{E}/suggest", body={"need": "drink", "candidates": [{"item": "drink:gone", "prior": 1}]}),
        422, "unknown_neuron", "suggest with a missing candidate")
    err(req(srv, "POST", f"{E}/suggest", body={"need": "drink", "candidates": DRINKS, "for": "cake:gone"}),
        422, "unknown_neuron", "suggest for a missing neuron")
    err(req(srv, "POST", f"{E}/suggest", body={"need": "drink", "candidates": [{"item": "drink:espresso", "prior": "x"}]}),
        422, "bad_prior", "suggest with a prior that isn't a number")
    err(req(srv, "POST", f"{E}/suggest", body={"need": "drink", "candidates": "drink:espresso"}), 400, "bad_request",
        "suggest with candidates that aren't a list")
    err(req(srv, "POST", f"{E}/commit", body={"item": "drink:gone"}), 422, "unknown_neuron", "commit a missing neuron")
    err(req(srv, "POST", f"{E}/commit", body={"item": "drink:espresso", "qty": 0}), 400, "bad_request", "commit qty 0")
    s, p, _ = req(srv, "POST", f"{E}/commit", body={"item": "drink:flat_white"})
    err((s, p, _), 409, "vetoed", "a vetoed commit")
    check(isinstance(p, dict) and p.get("reason"), f"a veto carries its reason: {p}")
    check(g.log.count == n0, "a refused suggest or commit wrote to the event log")

    # AC3: idempotency.
    s, p, _ = req(srv, "POST", f"{E}/commit", body={"item": "drink:espresso"}, headers={"Idempotency-Key": "k-1"})
    check(s == 200 and isinstance(p, dict) and "commitment" in p and not p.get("replayed"), f"commit: {s} {p}")
    first = p.get("commitment") if isinstance(p, dict) else None
    n0 = g.log.count
    s, p, _ = req(srv, "POST", f"{E}/commit", body={"item": "drink:espresso"}, headers={"Idempotency-Key": "k-1"})
    check(s == 200 and isinstance(p, dict) and p.get("replayed") is True and p.get("commitment") == first,
          f"a repeated key replays: {s} {p}")
    check(g.log.count == n0, "a replay wrote to the event log")
    err(req(srv, "POST", f"{E}/close", body={"outcome": "paid"}, headers={"Idempotency-Key": "k-1"}), 409,
        "idempotency_conflict", "a key reused for another operation")
    err(req(srv, "POST", f"{E}/commit", body={"item": "drink:espresso"}, headers={"Idempotency-Key": "k" * 129}),
        400, "bad_request", "an Idempotency-Key over 128 characters")
    check(g.log.count == n0, "a refused key wrote to the event log")

    # Withdraw, read, list, settle.
    cid = first.get("id") if isinstance(first, dict) else "x"
    s, p, _ = req(srv, "POST", f"{E}/commitments/{cid}/withdraw", body={})
    check(s == 200 and isinstance(p, dict) and any(c.get("id") == cid and c.get("status") == "withdrawn"
                                                    for c in p.get("commitments", [])), f"withdraw: {s} {p}")
    err(req(srv, "POST", f"{E}/commitments/{ep}:c999/withdraw", body={}), 404, "not_found", "withdraw unknown")
    s, p, _ = req(srv, "GET", E)
    check(s == 200 and isinstance(p, dict) and p.get("id") == ep and p.get("props") == {"table": "4"}, f"read: {s} {p}")
    err(req(srv, "GET", f"{B}/episodes/visit:9999"), 404, "not_found", "read an unknown episode")
    s, p, _ = req(srv, "GET", f"{B}/episodes?status=open&kind=visit&props.table=4")
    check(s == 200 and isinstance(p, dict) and [e.get("id") for e in p.get("episodes", [])] == [ep], f"list: {s} {p}")
    s, p, _ = req(srv, "GET", f"{B}/episodes?props.table=9")
    check(s == 200 and isinstance(p, dict) and p.get("episodes") == [], f"list filtered by props: {s} {p}")
    err(req(srv, "GET", f"{B}/episodes?status=bogus"), 400, "bad_request", "a bad status filter")
    s, p, _ = req(srv, "POST", f"{E}/suggest", body={"need": "drink", "candidates": DRINKS, "for": "cake:carrot"})
    sid = p.get("suggestion") if isinstance(p, dict) else None
    check(s == 200 and sid, f"second suggest: {s} {p}")
    err(req(srv, "POST", f"{E}/suggestions/{sid}", body={"outcome": "maybe"}), 400, "bad_request", "a bad outcome")
    err(req(srv, "POST", f"{E}/suggestions/{ep}:s999", body={"outcome": "lapsed"}), 404, "not_found",
        "settle an unknown suggestion")
    s, p, _ = req(srv, "POST", f"{E}/suggestions/{sid}", body={"outcome": "lapsed"})
    check(s == 200 and isinstance(p, dict) and p.get("outcome") == "lapsed", f"settle: {s} {p}")
    err(req(srv, "POST", f"{E}/suggestions/{sid}", body={"outcome": "accepted"}), 409, "already_settled", "settle twice")

    # AC3: limits and back-pressure.
    n0 = g.log.count
    err(req(srv, "POST", f"{E}/record", raw=json.dumps({"kind": "said", "data": {"t": "x" * 70000}}).encode()),
        413, "too_large", "a body over 64 KB")
    many = [{"item": "drink:espresso", "prior": 0.1}] * 201
    err(req(srv, "POST", f"{E}/suggest", body={"need": "drink", "candidates": many}), 413, "too_large",
        "more than 200 candidates")
    g.lock.acquire()
    try:
        res = req(srv, "POST", f"{E}/record", body={"kind": "said", "data": {"text": "hello"}})
    finally:
        g.lock.release()
    err(res, 503, "busy", "a request that can't take the brain's lock")
    check("Retry-After" in res[2] or "retry-after" in {k.lower() for k in res[2]}, f"503 without Retry-After: {res[2]}")
    check(g.log.count == n0, "a refused (413/503) request wrote to the event log")

    # Close and what follows it.
    s, p, _ = req(srv, "POST", f"{E}/close", body={"outcome": "paid"})
    check(s == 200 and isinstance(p, dict) and "learned" in p and "episode" in p, f"close: {s} {p}")
    err(req(srv, "POST", f"{E}/close", body={"outcome": "left"}), 409, "episode_closed", "close with another outcome")
    err(req(srv, "POST", f"{E}/record", body={"kind": "said"}), 409, "episode_closed", "record after the close")
    err(req(srv, "POST", f"{E}/advance", body={}), 404, "not_found", "advance isn't served")
    srv.shutdown(); srv.server_close()

    # AC4: one JSON line per request, with its fields, and no token, data or body.
    check(len(lines) == requests_made, f"{len(lines)} log lines for {requests_made} requests")
    for line in lines:
        try:
            rec = json.loads(line)
        except ValueError:
            problems.append(f"a log line isn't JSON: {line[:120]}"); continue
        missing = {"brain", "episode", "op", "status", "ms", "replayed"} - set(rec)
        check(not missing, f"a log line misses {sorted(missing)}: {line[:160]}")
        for secret in (TOKEN, "no dairy", "xxxxxxxx"):
            check(secret not in line, f"a log line carries {secret[:12]!r}: {line[:160]}")
finally:
    g.log.close()
if problems:
    print("DOD FAIL (server):\n  " + "\n  ".join(dict.fromkeys(problems))); sys.exit(1)
PY

# 3. AC4: the CLI prints where it listens, takes the token from the environment only, and shuts down cleanly.
python3 -I - "$WORK" <<'PY' || exit 1
import http.client, json, os, signal, subprocess, sys, tempfile, urllib.parse
repo = os.getcwd()
sys.path.insert(0, repo)
problems = []
d = tempfile.mkdtemp(dir=sys.argv[1])
env = dict(os.environ, NEURONS_BRAIN_TOKEN="cli-token", PYTHONPATH=repo)
bad = subprocess.run([sys.executable, "-m", "neurons.server", "--brain", d, "--port", "0", "--token", "x"],
                     env=env, capture_output=True, text=True, timeout=20)
if bad.returncode == 0:
    problems.append("the CLI accepts a token on the command line")
p = subprocess.Popen([sys.executable, "-m", "neurons.server", "--brain", d, "--port", "0"], env=env,
                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
try:
    line = p.stdout.readline()
    url = json.loads(line)["listening"]
    parts = urllib.parse.urlsplit(url)
    host, port = parts.hostname, parts.port
    c = http.client.HTTPConnection(host, port, timeout=10)
    c.request("POST", f"/v1/brains/{os.path.basename(d)}/episodes", body=json.dumps({"kind": "visit"}),
              headers={"Authorization": "Bearer cli-token", "Content-Type": "application/json"})
    r = c.getresponse(); body = json.loads(r.read()); c.close()
    if r.status != 201:
        problems.append(f"open through the CLI server: {r.status} {body}")
    p.send_signal(signal.SIGTERM)
    code = p.wait(timeout=10)
    if code != 0:
        problems.append(f"SIGTERM exit code {code}: {p.stderr.read()[-300:]}")
    from neurons import EpisodeBrain, open_brain
    g = open_brain(d, durable=False)
    try:
        EpisodeBrain(g).episode(body["id"])
    except Exception as exc:
        problems.append(f"the episode isn't there after a restart: {exc!r}")
    g.log.close()
except Exception as exc:
    problems.append(f"CLI probe crashed: {exc!r}; stderr: {p.stderr.read()[-300:] if p.poll() is not None else ''}")
finally:
    if p.poll() is None:
        p.kill()
if problems:
    print("DOD FAIL (cli):\n  " + "\n  ".join(problems)); sys.exit(1)
PY

# 4. AC6: the package installs into a fresh venv as 0.2.0, holds the server, and the README's examples run.
python3 -m venv "$WORK/venv" || fail "can't create a virtual environment"
"$WORK/venv/bin/pip" install -q "$REPO" >"$WORK/pip.log" 2>&1 || fail "pip install failed: $(tail -3 "$WORK/pip.log")"
( cd "$WORK" && "$WORK/venv/bin/python" -I - "$REPO" ) <<'PY' || exit 1
import importlib.metadata as md, os, re, subprocess, sys
repo = sys.argv[1]
problems = []
import neurons
dist = md.distribution("neurons")
if dist.version != "0.2.0" or getattr(neurons, "__version__", None) != "0.2.0":
    problems.append(f"version: dist {dist.version}, neurons.__version__ {getattr(neurons, '__version__', None)}")
if dist.requires:
    problems.append(f"runtime dependencies: {dist.requires}")
if "neurons/server.py" not in {str(f) for f in dist.files}:
    problems.append("the installed package has no neurons/server.py")
try:
    import neurons.server
except Exception as exc:
    problems.append(f"import neurons.server from the installed package: {exc!r}")
text = open(os.path.join(repo, "neurons", "README.md"), encoding="utf-8").read()
for needed in ("python -m neurons.server", "NEURONS_BRAIN_TOKEN", "idempotency_conflict", "Retry-After",
               "clients/typescript"):
    if needed not in text:
        problems.append(f"neurons/README.md doesn't mention {needed!r}")
blocks = re.findall(r"```python\n(.*?)```", text, re.S)
run = subprocess.run([sys.executable, "-I", "-c", "\n".join(blocks)], capture_output=True, text=True, timeout=120)
if run.returncode != 0:
    problems.append(f"the README's examples fail outside the repository: {run.stderr.strip()[-400:]}")
if problems:
    print("DOD FAIL (package):\n  " + "\n  ".join(problems)); sys.exit(1)
PY

# 5. AC5: the TypeScript client: no runtime dependencies, strict build, unit and end-to-end tests, a tarball that installs.
TS=clients/typescript
[ -f "$TS/package.json" ] || fail "$TS/package.json doesn't exist"
[ -f "$TS/package-lock.json" ] || fail "$TS/package-lock.json doesn't exist"
[ -f "$TS/README.md" ] || fail "$TS/README.md doesn't exist"
PKG=$(python3 -I - "$TS" <<'PY'
import json, re, sys
d = sys.argv[1]
p = json.load(open(f"{d}/package.json"))
t = json.load(open(f"{d}/tsconfig.json"))
bad = []
if p.get("dependencies"):
    bad.append(f"runtime dependencies: {p['dependencies']}")
for k, v in (p.get("devDependencies") or {}).items():
    if k not in ("typescript", "@types/node") or not re.fullmatch(r"\d+\.\d+\.\d+", v):
        bad.append(f"devDependency {k}@{v} (only typescript and @types/node, pinned exactly)")
if p.get("type") != "module":
    bad.append('package.json "type" is not "module"')
if not (p.get("scripts") or {}).get("build") or not (p.get("scripts") or {}).get("test"):
    bad.append("package.json has no build or test script")
if (t.get("compilerOptions") or {}).get("strict") is not True:
    bad.append("tsconfig.json isn't strict")
if bad:
    print("DOD FAIL (client package): " + "; ".join(bad), file=sys.stderr); sys.exit(1)
print(p["name"])
PY
) || exit 1
grep -rqs "neurons.server" "$TS/test" || fail "no end-to-end test in $TS/test starts neurons.server"
( cd "$TS" && { [ -d node_modules ] || npm ci --no-audit --no-fund --silent; } ) >"$WORK/npm.log" 2>&1 \
  || fail "npm ci failed: $(tail -3 "$WORK/npm.log")"
( cd "$TS" && npm run -s build ) >"$WORK/build.log" 2>&1 || fail "client build (tsc) failed: $(tail -5 "$WORK/build.log")"
( cd "$TS" && npm test ) >"$WORK/test.log" 2>&1 || fail "client tests failed: $(tail -15 "$WORK/test.log")"
grep -qE "^# fail 0" "$WORK/test.log" || fail "client test output has no '# fail 0': $(tail -5 "$WORK/test.log")"
passed=$(grep -oE "^# pass [0-9]+" "$WORK/test.log" | grep -oE "[0-9]+")
[ "${passed:-0}" -ge 10 ] || fail "only ${passed:-0} client tests pass (expected at least 10)"
TARBALL=$( cd "$TS" && npm pack --silent --pack-destination "$WORK" 2>/dev/null | tail -1 )
[ -f "$WORK/$TARBALL" ] || fail "npm pack produced no tarball"
mkdir -p "$WORK/app" && ( cd "$WORK/app" && npm init -y >/dev/null && \
  npm install --offline --no-audit --no-fund --silent "$WORK/$TARBALL" ) >"$WORK/inst.log" 2>&1 \
  || fail "the tarball doesn't install offline: $(tail -3 "$WORK/inst.log")"
( cd "$WORK/app" && node --input-type=module -e "
  const m = await import('$PKG');
  if (typeof m.BrainClient !== 'function' || typeof m.BrainError !== 'function') throw new Error('missing exports');
  const c = new m.BrainClient({ baseUrl: 'http://127.0.0.1:1', brain: 'b', token: 't' });
  for (const k of ['health','brainInfo','openEpisode','episode','episodes','record','suggest','commit','withdraw','settle','closeEpisode'])
    if (typeof c[k] !== 'function') throw new Error('BrainClient has no ' + k);
" ) >"$WORK/import.log" 2>&1 || fail "the installed tarball doesn't import: $(tail -3 "$WORK/import.log")"

# 6. Suite green and grown; the waiter's scripts run; the docs name what was built.
out=$(python3 -m unittest discover -s tests -t tests 2>&1 | tail -3)
echo "$out" | grep -q "^OK" || fail "tests are not green: $out"
n=$(echo "$out" | grep -oE "Ran [0-9]+" | grep -oE "[0-9]+")
[ "${n:-0}" -gt "$BASE_TESTS" ] || fail "the suite didn't grow: ${n:-0} tests (base $BASE_TESTS)"
python3 simulate.py >/dev/null 2>&1 || fail "simulate.py fails"
python3 demo.py >/dev/null 2>&1 || fail "demo.py fails"
grep -q "## 0.2.0" neurons/CHANGELOG.md || fail "neurons/CHANGELOG.md has no 0.2.0 section"
grep -q "neurons/server.py" docs/BRAIN_SERVER_DESIGN.md || fail "the design's 'Built so far' doesn't name neurons/server.py"
grep -q "clients/typescript" README.md || fail "README.md doesn't point at clients/typescript"

echo "DOD PASS"
