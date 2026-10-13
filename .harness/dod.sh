#!/usr/bin/env bash
# Definition of Done: masking personal data + staff channel with kitchen tickets (feature task).
# The probe below drives the real code through the frozen interfaces in GOAL.md; it doesn't rely on the
# implementation's own tests.
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
BASE=47c8856fc58e511fd9f89787a5ece8b4eeb550a1
fail() { echo "DOD FAIL: $*"; exit 1; }

# 1. No existing test removed or renamed (anti-weakening), and protected files untouched.
missing=$(python3 -I - "$BASE" <<'EOF'
import re, subprocess, sys
base = sys.argv[1]
files = subprocess.run(["git", "ls-tree", "--name-only", base, "tests/"], capture_output=True, text=True).stdout.split()
gone = []
for f in files:
    if not f.endswith(".py"):
        continue
    old = subprocess.run(["git", "show", f"{base}:{f}"], capture_output=True, text=True).stdout
    try:
        new = open(f, encoding="utf-8").read()
    except FileNotFoundError:
        new = ""
    for name in re.findall(r"def (test_\w+)", old):
        if not re.search(rf"def {name}\b", new):
            gone.append(f"{f}::{name}")
print(" ".join(gone))
EOF
)
[ -z "$missing" ] || fail "existing tests removed or renamed: $missing"
changed=$(git diff --name-only "$BASE" -- waiter_brain/safety.py waiter_brain/recommender.py .claude requirements.txt)
[ -z "$changed" ] || fail "protected files changed: $changed"

# 2. No new third-party imports.
python3 -I - <<'EOF' || exit 1
import ast, pathlib, sys
allowed = {("waiter_brain/llm.py", "anthropic"), ("waiter_brain/customer.py", "anthropic"),
           ("tests/test_llm.py", "anthropic")}
local = {"waiter_brain", "helpers"} | {p.stem for p in pathlib.Path("tests").glob("*.py")}
bad = []
for path in [*pathlib.Path("waiter_brain").glob("*.py"), *pathlib.Path("tests").glob("*.py"),
             pathlib.Path("simulate.py"), pathlib.Path("demo.py")]:
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
            [node.module] if isinstance(node, ast.ImportFrom) and node.level == 0 and node.module else [])
        for n in names:
            top = n.split(".")[0]
            if top not in sys.stdlib_module_names and top not in local and (str(path), top) not in allowed:
                bad.append(f"{path}: {top}")
if bad:
    print("DOD FAIL: new third-party imports: " + ", ".join(bad)); sys.exit(1)
EOF

# 3. Behaviour probe through the frozen interfaces (AC1–AC4).
probe_dir=$(mktemp -d)
trap 'rm -rf "$probe_dir"' EXIT
python3 -I - "$PWD" "$probe_dir" <<'EOF' || exit 1
import json, os, sys, threading, urllib.error, urllib.request
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
work = sys.argv[2]
problems = []
def check(ok, what):
    if not ok:
        problems.append(what)

try:
    from waiter_brain.privacy import mask
except Exception as exc:
    print(f"DOD FAIL: waiter_brain.privacy.mask is not importable: {exc}"); sys.exit(1)
from waiter_brain import Graph, Waiter, open_brain
from waiter_brain.llm import LLMUnderstander, build_schema
from waiter_brain.proactive import tick
from waiter_brain.server import serve
from waiter_brain.store import compact

CARD, PHONE, EMAIL = "4111 1111 1111 1111", "+34 612 345 678", "ana@example.com"

# AC1: masking before the LLM and the disk
check(CARD not in mask(f"card {CARD}") and "[card]" in mask(f"card {CARD}"), "mask() doesn't mask a card number")
check(EMAIL not in mask(f"mail {EMAIL}"), "mask() doesn't mask an email address")
check(PHONE not in mask(f"call {PHONE}"), "mask() doesn't mask a phone number")
check(mask("3 Estrellas please") == "3 Estrellas please", "mask() changes an ordinary order")
sent = []
def create(**req):
    sent.append(json.dumps(req))
    out = {"intent": "unknown", "items": [], "allergens": [], "kind": "none", "category": "none",
           "no_allergies": False, "sentiment": "none"}
    return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=json.dumps(out))])
brain = os.path.join(work, "brain")
w = Waiter(open_brain(brain, durable=False))
w.nlu = LLMUnderstander(w.g, client=SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create))))
vid = w.open_visit(1).visit_id
w.handle(vid, f"My card is {CARD}, call me on {PHONE} or write to {EMAIL}")
check(sent, "the LLM was never called")
for secret in (CARD, PHONE, EMAIL):
    check(not any(secret in r for r in sent), f"{secret!r} reached the LLM request")
compact(w.g, brain)
w.handle(vid, f"Again: {CARD}")
w.g.log.close()
disk = "".join(open(os.path.join(root, f), encoding="utf-8").read()
               for root, _, files in os.walk(brain) for f in files)
for secret in (CARD, PHONE, EMAIL):
    check(secret not in disk, f"{secret!r} was written to disk")
check("[card]" in disk, "the masked placeholder [card] wasn't stored")
w = Waiter(Graph())
v2 = w.open_visit(2).visit_id
w.handle(v2, "No allergies")
w.handle(v2, "3 Estrellas please")
check(w.bill(v2)["lines"] and w.bill(v2)["lines"][0]["qty"] == 3, "'3 Estrellas please' no longer orders three")

# AC4 (understanding): call_staff
check("call_staff" in build_schema(Waiter(Graph()).g)["properties"]["intent"]["enum"], "call_staff not in the LLM schema")

# AC2-AC4 over HTTP, on a controllable clock
class Clock:
    now = 1_760_000_000.0
    def __call__(self): return self.now
clock = Clock()
w = Waiter(Graph(clock=clock))
TOKEN = "staff-secret"
server = serve(w, port=0, staff_token=TOKEN)
threading.Thread(target=server.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{server.server_address[1]}"
def call(method, path, token=TOKEN):
    req = urllib.request.Request(base + path, data=b"{}" if method == "POST" else None, method=method,
                                 headers={"Content-Type": "application/json",
                                          **({"Authorization": f"Bearer {token}"} if token else {})})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b"{}")
try:
    check(call("GET", "/staff/tickets", token=None)[0] == 401, "staff API without a token isn't 401")
    check(call("GET", "/staff/tickets", token="wrong")[0] == 401, "staff API with a wrong token isn't 401")
    vid = w.open_visit(3).visit_id
    w.handle(vid, "I'm allergic to nuts")
    w.handle(vid, "The ribeye please")
    w.handle(vid, "No thanks")
    w.handle(vid, "No thanks")
    code, body = call("GET", "/staff/tickets")
    tickets = body.get("tickets", []) if code == 200 else []
    rib = [t for t in tickets if t.get("item") == "item:ribeye-steak"]
    check(len(rib) == 1, f"no single ticket for the ribeye: {code} {body}")
    if rib:
        t = rib[0]
        check(t.get("status") == "new" and t.get("table") == "3" and t.get("qty") == 1, f"ticket fields wrong: {t}")
        check(any("nut" in a for a in t.get("allergies", [])), f"ticket doesn't carry the nut allergy: {t}")
        check(call("POST", f"/staff/tickets/{t['id']}/preparing")[0] == 200, "new -> preparing refused")
        clock.now += 5 * 60
        code, served = call("POST", f"/staff/tickets/{t['id']}/served")
        check(code == 200 and served.get("status") == "served", f"preparing -> served failed: {code} {served}")
        check(call("POST", f"/staff/tickets/{t['id']}/preparing")[0] == 409, "served -> preparing not refused with 409")
        check(call("POST", "/staff/tickets/ticket:nope/served")[0] == 404, "unknown ticket isn't 404")
        fired = None
        for minute in range(1, 16):  # served 5 min after ordering; check-back due ~4 min later
            clock.now += 60
            r = tick(w, vid)
            if r:
                fired = (r.intent, minute)
                break
        check(fired and fired[0] == "proactive:check_back", f"check-back didn't follow the real serving time: {fired}")
    v4 = w.open_visit(4).visit_id
    w.handle(v4, "We'll have the pear salad")
    w.handle(v4, "Oh wait, I'm allergic to nuts")
    salad = [t for t in call("GET", "/staff/tickets")[1].get("tickets", []) if t.get("visit") == v4]
    check(salad and salad[0].get("status") == "cancelled", f"allergy cancellation didn't cancel the ticket: {salad}")
    check(call("POST", f"/staff/tickets/{salad[0]['id']}/served")[0] == 409 if salad else False,
          "cancelled -> served not refused with 409")
    v5 = w.open_visit(5).visit_id
    r = w.handle(v5, "Can I speak to a human, please?")
    check(r.intent == "call_staff", f"'Can I speak to a human, please?' is {r.intent!r}, not call_staff")
    alerts = call("GET", "/staff/alerts")[1].get("alerts", [])
    check(any(a.get("visit") == v5 and a.get("table") == "5" for a in alerts), f"no alert for table 5: {alerts}")
    check(call("POST", f"/staff/alerts/{v5}/resolve")[0] == 200, "resolving the alert failed")
    alerts = call("GET", "/staff/alerts")[1].get("alerts", [])
    check(not any(a.get("visit") == v5 for a in alerts), "the alert is still listed after resolving")
finally:
    server.shutdown()
    server.server_close()

disabled = serve(Waiter(Graph()), port=0)
threading.Thread(target=disabled.serve_forever, daemon=True).start()
try:
    urllib.request.urlopen(f"http://127.0.0.1:{disabled.server_address[1]}/staff/tickets")
    problems.append("staff API without a configured token isn't 403")
except urllib.error.HTTPError as e:
    check(e.code == 403, f"staff API without a configured token returns {e.code}, not 403")
finally:
    disabled.shutdown()
    disabled.server_close()

if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems)); sys.exit(1)
EOF

# 4. The suite is green and has grown.
out=$(python3 -m unittest discover -s tests -t tests 2>&1 | tail -3)
echo "$out" | grep -q "^OK" || fail "tests are not green: $out"
n=$(echo "$out" | sed -n 's/^Ran \([0-9]*\) tests.*/\1/p')
[ "${n:-0}" -gt 113 ] || fail "the suite didn't grow beyond the base's 113 tests (ran ${n:-0})"

# 5. Documented.
grep -q "/staff/tickets" README.md || fail "README.md doesn't document the staff API"
grep -q "\[card\]" README.md || fail "README.md doesn't document masking"

echo "DOD PASS"
