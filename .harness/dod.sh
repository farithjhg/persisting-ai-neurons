#!/usr/bin/env bash
# Definition of Done: abandoned visits, learning from actions, long-term memory (bug fix).
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
BASE=411b0d23ec5634e211bc50d9632fb4682282931b
fail() { echo "DOD FAIL: $*"; exit 1; }

# 1. Every base test still exists; protected files unchanged.
for f in $(git ls-tree -r --name-only "$BASE" tests/ | grep '\.py$'); do
  [ -f "$f" ] || fail "base test file removed: $f"
  for t in $(git show "$BASE:$f" | grep -oE '^\s+def (test_[A-Za-z0-9_]+)' | awk '{print $2}'); do
    grep -q "def $t\b" "$f" || fail "base test removed or renamed: $f::$t"
  done
done
changed=$(git diff --name-only "$BASE" -- waiter_brain/safety.py waiter_brain/recommender.py .claude requirements.txt)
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

# 3. Behaviour probe (AC1-AC3).
python3 -I - <<'PY' || exit 1
import os, shutil, sys, tempfile
sys.path.insert(0, os.getcwd())
problems = []
def check(ok, msg):
    if not ok:
        problems.append(msg)
try:
    from waiter_brain import Waiter, open_brain
    from waiter_brain.graph import LEARNED
    from waiter_brain.orchestrator import Orchestrator, Policy
    from waiter_brain.recommender import rank
    from waiter_brain.store import compact
    from waiter_brain.waiter import VisitClosed
except Exception as exc:
    print(f"DOD FAIL: import: {exc}"); sys.exit(1)
MIN, DAY = 60.0, 86400.0
class Clock:
    now = 1_760_000_000.0
    def __call__(self): return self.now
def brain():
    d = tempfile.mkdtemp(prefix="dod-"); c = Clock()
    return d, c, Waiter(open_brain(d, clock=c, durable=False))
def w_of(w, src, dst): return w.g.effective_weight(src, "pairs_with", dst) if w.g.edge(src, "pairs_with", dst, LEARNED) else None
RIB, MAL, RIO = "item:ribeye-steak", "item:malbec", "item:rioja"
def first_pairing(w):
    v = w.open_visit(9).visit_id; w.handle(v, "No allergies"); w.handle(v, "The ribeye please")
    pend = [w.g.node(e.dst) for e in w.g.out(v, "recommended") if w.g.node(e.dst).props["outcome"] == "pending"]
    item = pend[-1].props["item"] if pend else None
    w.handle(v, "Here you go"); return item

# AC1: abandoned visits
d, c, w = brain()
try:
    check(getattr(Policy(), "abandon_after_minutes", None) == 240, "Policy.abandon_after_minutes isn't 240")
    o = Orchestrator(w)
    token = w.g.node("table:3").props["token"]
    v = w.scan(token).visit_id
    for t in ("No allergies", "The ribeye please", "Yes please", "Delicious, thank you"):
        w.handle(v, t)
    c.now += 30 * MIN
    check(w.scan(token).visit_id == v, "a guest scanning after 30 quiet minutes doesn't join the party")
    c.now += 5 * 60 * MIN
    r = o.cycle()
    vp = w.g.node(v).props
    check(vp.get("status") == "closed" and vp.get("outcome") == "abandoned", f"quiet visit not abandoned: {vp.get('status')}/{vp.get('outcome')}")
    check(v in r.get("abandoned", []), f"cycle didn't report the abandoned visit: {r.get('abandoned')}")
    check(vp.get("consolidated"), "the abandoned visit wasn't learned from")
    check((w_of(w, RIB, MAL) or 0) > 0, "the accepted pairing of the abandoned visit wasn't learned")
    v2 = w.scan(token).visit_id
    check(v2 != v, "a guest scanning after the visit was abandoned joined the old visit")
    try:
        w.abandon_visit(v); check(False, "abandoning a closed visit didn't raise VisitClosed")
    except VisitClosed:
        pass
    c.now += 2 * DAY; r = o.cycle()
    check(v in r.get("archived", []), "the abandoned visit wasn't stored away after a day")
    c.now += 91 * DAY; r = o.cycle()
    check(v in r.get("forgotten", []), "the abandoned visit wasn't forgotten after 90 days")
    # scan alone (no orchestrator) after 5 quiet hours starts a new visit
    t5 = w.g.node("table:5").props["token"]
    a = w.scan(t5).visit_id; w.handle(a, "No allergies")
    c.now += 5 * 60 * MIN
    b = w.scan(t5).visit_id
    check(b != a and w.g.node(a).props.get("outcome") == "abandoned", "scan after 5 quiet hours didn't abandon and reseat")
    pv = w.open_visit(6).visit_id; w.handle(pv, "No allergies"); w.handle(pv, "A cola please"); w.handle(pv, "Here you go")
    check(w.g.node(pv).props.get("outcome") == "paid", "a paid visit doesn't have outcome 'paid'")
except Exception as exc:
    problems.append(f"probe crashed: {exc!r}")
finally:
    w.g.log.close(); shutil.rmtree(d, ignore_errors=True)

# AC2: learning follows what guests did
d, c, w = brain()
try:
    for _ in range(3):
        v = w.open_visit(2).visit_id
        for t in ("No allergies", "The ribeye please", "No thanks", "No thanks", "Rioja Reserva please", "Here you go"):
            w.handle(v, t)
        c.now += 3600
    check((w_of(w, RIB, RIO) or 0) > 0, f"declined-then-ordered Rioja learned as {w_of(w, RIB, RIO)}, not positive")
    check(first_pairing(w) == RIO, "the next ribeye guest isn't offered the Rioja first")
except Exception as exc:
    problems.append(f"probe crashed: {exc!r}")
finally:
    w.g.log.close(); shutil.rmtree(d, ignore_errors=True)
d, c, w = brain()
try:
    v = w.open_visit(2).visit_id
    for t in ("No allergies", "The ribeye please", "No thanks", "No thanks", "An IPA please", "Here you go"):
        w.handle(v, t)
    check((w_of(w, RIB, MAL) or 0) < 0, f"a genuine decline of the Malbec learned as {w_of(w, RIB, MAL)}, not negative")
except Exception as exc:
    problems.append(f"probe crashed: {exc!r}")
finally:
    w.g.log.close(); shutil.rmtree(d, ignore_errors=True)

# AC3: long-term memory
d, c, w = brain()
try:
    for _ in range(20):
        v = w.open_visit(2).visit_id
        for t in ("No allergies", "The ribeye please", "Yes please", "Here you go"):
            w.handle(v, t)
        c.now += 3600
    o = Orchestrator(w)
    c.now += 365 * DAY
    o.cycle()
    check(w.g.edge(RIB, "pairs_with", MAL, LEARNED) is not None, "the 20-guest pairing was pruned after a quiet year")
    check((w_of(w, RIB, MAL) or 0) >= 0.5, f"the 20-guest pairing is {w_of(w, RIB, MAL)} after a quiet year, below 0.5")
    single = [e for e in w.g.edges.values() if e.layer == LEARNED and e.dst == "item:cola"]
    v = w.open_visit(4).visit_id
    for t in ("No allergies", "A cola please", "Here you go"):
        w.handle(v, t)
    c.now += 365 * DAY; o.cycle()
    check(not any(e.layer == LEARNED and e.dst == "item:cola" for e in w.g.edges.values()),
          "a single-visit synapse wasn't pruned after a quiet year")
    before = w_of(w, RIB, MAL)
    compact(w.g, d); w.g.log.close(); w = Waiter(open_brain(d, clock=c, durable=False))
    check(w_of(w, RIB, MAL) is not None and abs(w_of(w, RIB, MAL) - before) < 1e-6,
          f"long-term weight changed across compaction + restart: {before} -> {w_of(w, RIB, MAL)}")
    check(first_pairing(w) == MAL, "the long-term pairing isn't offered first after a quiet year")
except Exception as exc:
    problems.append(f"probe crashed: {exc!r}")
finally:
    w.g.log.close(); shutil.rmtree(d, ignore_errors=True)

if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems)); sys.exit(1)
PY

# 4. Suite green and grown; scripts run; README documents it.
out=$(python3 -m unittest discover -s tests -t tests 2>&1 | tail -3)
echo "$out" | grep -q "^OK" || fail "tests are not green: $out"
n=$(echo "$out" | grep -oE "Ran [0-9]+" | grep -oE "[0-9]+")
[ "${n:-0}" -gt 240 ] || fail "the suite didn't grow: ${n:-0} tests (base 240)"
python3 simulate.py >/dev/null 2>&1 || fail "simulate.py fails"
python3 demo.py >/dev/null 2>&1 || fail "demo.py fails"
grep -qi "abandoned" README.md || fail "README.md doesn't document abandoned visits"
grep -qi "long-term" README.md || fail "README.md doesn't document long-term memory"

echo "DOD PASS"
