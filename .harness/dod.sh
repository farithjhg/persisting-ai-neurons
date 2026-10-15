#!/usr/bin/env bash
# Definition of Done: no single classification by Claude causes a lasting effect without a deterministic check.
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
BASE=69dc24dbdce453606915b11f9620ed77920f32b7
fail() { echo "DOD FAIL: $*"; exit 1; }

# 1. Every base test still exists; protected files unchanged.
for f in $(git ls-tree -r --name-only "$BASE" tests/ | grep '\.py$'); do
  [ -f "$f" ] || fail "base test file removed: $f"
  for t in $(git show "$BASE:$f" | grep -oE '^\s+def (test_[A-Za-z0-9_]+)' | awk '{print $2}'); do
    grep -q "def $t\b" "$f" || fail "base test removed or renamed: $f::$t"
  done
done
changed=$(git diff --name-only "$BASE" -- waiter_brain/safety.py waiter_brain/recommender.py waiter_brain/nlu.py neurons .claude requirements.txt)
[ -z "$changed" ] || fail "protected files changed: $changed"

# 2. No new third-party imports.
python3 -I - <<'PY' || exit 1
import ast, glob, sys
std = set(sys.stdlib_module_names)
allowed = {("anthropic", f) for f in ("waiter_brain/llm.py", "waiter_brain/customer.py", "tests/test_llm.py")}
bad = []
for f in glob.glob("waiter_brain/*.py") + glob.glob("neurons/*.py") + glob.glob("tests/*.py") + glob.glob("tests/brain/*.py") + ["simulate.py", "demo.py"]:
    f = f.replace("\\", "/")  # glob gives backslashes on Windows; the allowed set uses slashes
    for n in ast.walk(ast.parse(open(f, encoding="utf-8").read())):
        mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
               [n.module] if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module else []
        for m in mods:
            top = m.split(".")[0]
            if top not in std and top not in ("waiter_brain", "neurons", "helpers", "brain") and (top, f) not in allowed:
                bad.append(f"{f}: {m}")
if bad:
    print("DOD FAIL: third-party imports:", bad); sys.exit(1)
PY

# 3. Behaviour probe (AC1-AC3) with a fake Claude: scripted answers for some messages; any other message makes the
#    fake fail, so the keyword matcher answers it (the production fallback).
python3 -I - <<'PY' || exit 1
import json, logging, os, sys
logging.disable(logging.WARNING)  # the scripted fallbacks are expected
from types import SimpleNamespace
sys.path.insert(0, os.getcwd())
problems = []
def check(ok, msg):
    if not ok:
        problems.append(msg)
try:
    from waiter_brain import Graph, Waiter
    from waiter_brain.graph import LEARNED
    from waiter_brain.llm import LLMUnderstander
except Exception as exc:
    print(f"DOD FAIL: import: {exc}"); sys.exit(1)

def result(intent, items=(), no_allergies=False, sentiment="none"):
    return {"intent": intent, "items": [{"item": i, "qty": q} for i, q in items], "allergens": [], "kind": "none",
            "category": "none", "no_allergies": no_allergies, "sentiment": sentiment}

class FakeClient:
    def __init__(self, script):
        self.script = script
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))
    def _create(self, **req):
        said = req["messages"][-1]["content"].rsplit("Customer's new message: ", 1)[1]
        if said not in self.script:
            raise ConnectionError("not scripted: the keyword matcher answers")
        return SimpleNamespace(stop_reason="end_turn",
                               content=[SimpleNamespace(type="text", text=json.dumps(self.script[said]))])

def waiter(script):
    g = Graph(); w = Waiter(g); w.nlu = LLMUnderstander(g, client=FakeClient(script)); return w
def props(w, v): return w.g.node(v).props
def popularity(w, item):
    return w.g.effective_weight("restaurant:main", "popular", item) if w.g.edge("restaurant:main", "popular", item, LEARNED) else 0.0
RIB = "item:ribeye-steak"

def probe(name, fn):
    try:
        fn()
    except Exception as exc:
        problems.append(f"{name} probe crashed: {exc!r}")

# AC1: payment needs agreement
def ac1():
    w = waiter({"I think we're ready to settle up": result("pay"),
                "Card": result("pay"), "Here you go": result("pay")})
    v = w.open_visit(1).visit_id
    for t in ("No allergies", "A cola please"):
        w.handle(v, t)
    r = w.handle(v, "I think we're ready to settle up")
    check(props(w, v)["status"] == "open", "Claude alone heard a payment and the visit closed")
    check("How would you like to pay?" in r.text and "Total" in r.text, f"no bill and payment question: {r.text!r}")
    w.handle(v, "Card")
    check(props(w, v)["status"] == "closed" and props(w, v).get("outcome") == "paid", "a payment both hear didn't close the visit")
    v2 = w.open_visit(2).visit_id
    for t in ("No allergies", "A cola please", "Here you go"):
        w.handle(v2, t)
    check(props(w, v2)["status"] == "closed", "'Here you go' (both hear a payment) no longer closes the visit")
probe("AC1", ac1)

# AC2: "no allergies" needs agreement
def ac2():
    w = waiter({"Nobody here is allergic to anything": result("no_allergies", no_allergies=True),
                "Two Estrellas, we can eat anything": result("order", [("item:estrella", 2)], no_allergies=True),
                "Nah, we're sorted": result("reject"),
                "None of us, thanks": result("no_allergies", no_allergies=True)})
    v = w.open_visit(1).visit_id
    r = w.handle(v, "Nobody here is allergic to anything")
    check(props(w, v)["allergy_check"] == "pending", f"Claude alone recorded allergy_check={props(w, v)['allergy_check']}")
    check("Just to be sure" in r.text, f"the waiter didn't ask again: {r.text!r}")
    check(props(w, v).get("allergy_question_open") is True, "the allergy question isn't open after asking again")
    w.handle(v, "No allergies")
    check(props(w, v)["allergy_check"] == "none", "'No allergies' after asking again didn't record none")
    v2 = w.open_visit(2).visit_id
    w.handle(v2, "Two Estrellas, we can eat anything")
    check(w.bill(v2)["total"] == 8.0, "the order carrying Claude's no_allergies flag wasn't placed")
    check(props(w, v2)["allergy_check"] == "pending", "Claude's no_allergies flag alone recorded none")
    v3 = w.open_visit(3).visit_id
    r = w.handle(v3, "Nah, we're sorted")
    check(props(w, v3)["allergy_check"] == "pending", "Claude's reject while the allergy question is open recorded none")
    check("Just to be sure" in r.text, f"the waiter didn't ask again after Claude's reject: {r.text!r}")
    v4 = w.open_visit(4).visit_id
    w.handle(v4, "None of us, thanks")
    check(props(w, v4)["allergy_check"] == "none", "'None of us, thanks' (both hear it) didn't record none")
probe("AC2", ac2)

# AC3: feedback without a sentiment is neutral
def ac3():
    w = waiter({"The steak was certainly interesting": result("feedback", [(RIB, 1)])})
    v = w.open_visit(1).visit_id
    for t in ("No allergies", "The ribeye please", "No thanks", "No thanks"):
        w.handle(v, t)
    r = w.handle(v, "The steak was certainly interesting")
    check(not props(w, v).get("needs_staff"), "feedback without a sentiment raised a staff alert")
    check("enjoying" not in r.text, f"the reply claims the guest is enjoying it: {r.text!r}")
    fb = [w.g.node(e.dst).props.get("sentiment") for e in w.g.out(v, "gave_feedback")]
    check(fb == ["neutral"], f"feedback recorded as {fb}, not ['neutral']")
    w.handle(v, "Here you go")
    check(abs(popularity(w, RIB) - 0.1) < 1e-6, f"ribeye popularity {popularity(w, RIB):.3f}, not 0.1 (an order alone)")
    for text, expected in (("Delicious, thank you", 0.4), ("The steak is overcooked", -0.4)):
        w = waiter({})
        v = w.open_visit(1).visit_id
        for t in ("No allergies", "The ribeye please", "No thanks", "No thanks", text, "Here you go"):
            w.handle(v, t)
        check(abs(popularity(w, RIB) - expected) < 1e-6, f"{text!r} learned {popularity(w, RIB):.3f}, not {expected}")
probe("AC3", ac3)

if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems)); sys.exit(1)
PY

# 4. Suite green and grown; scripts run; README documents it.
out=$(python3 -m unittest discover -s tests -t tests 2>&1 | tail -3)
echo "$out" | grep -q "^OK" || fail "tests are not green: $out"
n=$(echo "$out" | grep -oE "Ran [0-9]+" | grep -oE "[0-9]+")
[ "${n:-0}" -gt 279 ] || fail "the suite didn't grow: ${n:-0} tests (base 279)"
python3 simulate.py >/dev/null 2>&1 || fail "simulate.py fails"
python3 demo.py >/dev/null 2>&1 || fail "demo.py fails"
grep -qi "keyword matcher agrees\|both hear" README.md || fail "README.md doesn't document the agreement rule"

echo "DOD PASS"
