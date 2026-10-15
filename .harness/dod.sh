#!/usr/bin/env bash
# Definition of Done: long-term memory needs enough distinct episodes (finding 4).
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
BASE=b112d9d413f910c0609f4a197e446bcffe383dba
fail() { echo "DOD FAIL: $*"; exit 1; }

# 1. Every base test still exists; protected files unchanged.
for f in $(git ls-tree -r --name-only "$BASE" tests/ | grep '\.py$'); do
  [ -f "$f" ] || fail "base test file removed: $f"
  for t in $(git show "$BASE:$f" | grep -oE '^\s+def (test_[A-Za-z0-9_]+)' | awk '{print $2}'); do
    grep -q "def $t\b" "$f" || fail "base test removed or renamed: $f::$t"
  done
done
changed=$(git diff --name-only "$BASE" -- waiter_brain/safety.py waiter_brain/recommender.py waiter_brain/nlu.py \
  waiter_brain/llm.py waiter_brain/graph.py waiter_brain/store.py .claude requirements.txt)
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
    from neurons import graph as G
    from neurons import ColdStorage, compact, open_brain
    from waiter_brain import Waiter
    from waiter_brain.orchestrator import Orchestrator
except Exception as exc:
    print(f"DOD FAIL: import: {exc}"); sys.exit(1)
MIN, DAY = 60.0, 86400.0
RIB, MAL = "item:ribeye-steak", "item:malbec"
class Clock:
    now = 1_760_000_000.0
    def __call__(self): return self.now
def probe(name, fn):
    try:
        fn()
    except Exception as exc:
        problems.append(f"{name} probe crashed: {exc!r}")

def waiter_brain():
    d = tempfile.mkdtemp(prefix="dod-"); c = Clock()
    return d, c, Waiter(open_brain(d, clock=c, durable=False))
def learned(w, src, rel, dst):
    return w.g.effective_weight(src, rel, dst) if w.g.edge(src, rel, dst, G.LEARNED) else None
def guests(w, c, n, lines):
    for _ in range(n):
        v = w.open_visit(2).visit_id
        for t in lines:
            w.handle(v, t)
        c.now += 3600
ACCEPT = ("No allergies", "The ribeye please", "Yes please", "Here you go")
PRAISE = ("No allergies", "The ribeye please", "No thanks", "No thanks", "Delicious, thank you", "Here you go")
def first_pairing(w):
    v = w.open_visit(9).visit_id; w.handle(v, "No allergies"); w.handle(v, "The ribeye please")
    pend = [w.g.node(e.dst) for e in w.g.out(v, "recommended") if w.g.node(e.dst).props["outcome"] == "pending"]
    w.handle(v, "Here you go"); return pend[-1].props["item"] if pend else None

# AC1: three guests aren't long-term memory
def ac1():
    check(getattr(G, "LONG_TERM_EPISODES", None) == 5, "LONG_TERM_EPISODES isn't 5")
    d, c, w = waiter_brain()
    try:
        guests(w, c, 3, ACCEPT)
        check((learned(w, RIB, "pairs_with", MAL) or 0) >= G.LONG_TERM_AT, "three accepts didn't pass LONG_TERM_AT")
        c.now += 365 * DAY; Orchestrator(w).cycle()
        check(learned(w, RIB, "pairs_with", MAL) is None,
              f"a pairing three guests accepted is still there after a quiet year: {learned(w, RIB, 'pairs_with', MAL)}")
    finally:
        w.g.log.close(); shutil.rmtree(d, ignore_errors=True)
    d, c, w = waiter_brain()
    try:
        guests(w, c, 3, PRAISE)
        check((learned(w, "restaurant:main", "popular", RIB) or 0) >= G.LONG_TERM_AT, "three praised orders didn't pass LONG_TERM_AT")
        c.now += 365 * DAY; Orchestrator(w).cycle()
        check(learned(w, "restaurant:main", "popular", RIB) is None,
              f"popularity from three visits is still there after a quiet year: {learned(w, 'restaurant:main', 'popular', RIB)}")
    finally:
        w.g.log.close(); shutil.rmtree(d, ignore_errors=True)
probe("AC1", ac1)

# AC2: five guests are
def ac2():
    d, c, w = waiter_brain()
    try:
        guests(w, c, 5, ACCEPT)
        c.now += 365 * DAY; Orchestrator(w).cycle()
        before = learned(w, RIB, "pairs_with", MAL)
        check(before is not None and before >= 0.5, f"a pairing five guests accepted is {before} after a quiet year")
        compact(w.g, d); w.g.log.close(); w = Waiter(open_brain(d, clock=c, durable=False))
        after = learned(w, RIB, "pairs_with", MAL)
        check(after is not None and before is not None and abs(after - before) < 1e-6,
              f"five-guest pairing changed across compaction + restart: {before} -> {after}")
        c.now += 365 * DAY
        check(abs((learned(w, RIB, "pairs_with", MAL) or 0) - (before or -1)) < 1e-6, "the five-guest floor didn't hold a second year")
        check(first_pairing(w) == MAL, "the five-guest pairing isn't offered first")
    finally:
        w.g.log.close(); shutil.rmtree(d, ignore_errors=True)
probe("AC2", ac2)

# AC3: the brain counts episodes, not calls (no waiter)
def brain(c):
    g = G.Graph(clock=c)
    for n in ("a", "b"):
        g.add_node(n, "thing", G.FACT)
    return g
def ac3():
    c = Clock(); g = brain(c)
    for ep in ("e1", "e1", "e2", "e3", "e4"):  # e1 twice: four distinct episodes
        g.reinforce("a", "rel", "b", 0.5, episode=ep)
    check(g.evidence("a", "rel", "b") == {"+": 4, "-": 0}, f"evidence after e1,e1,e2,e3,e4 is {g.evidence('a', 'rel', 'b')}")
    c.now += 365 * DAY
    check(abs(g.effective_weight("a", "rel", "b")) < 0.01, "four episodes (peak 2.0) already keep a floor")
    c = Clock(); g = brain(c)
    for ep in ("e1", "e2", "e3", "e4", "e5"):
        g.reinforce("a", "rel", "b", 0.5, episode=ep)
    c.now += 365 * DAY
    check(abs(g.effective_weight("a", "rel", "b") - 0.25 * 2.5) < 1e-6, "five episodes (peak 2.5) don't keep the floor")
    c = Clock(); g = brain(c)
    for ep in ("n1", "n2", "n3", "n4", "n5"):
        g.reinforce("a", "rel", "b", 0.5, episode=ep)
    g.reinforce("a", "rel", "b", -0.1, episode="n6")
    check(g.evidence("a", "rel", "b") == {"+": 5, "-": 1}, f"directions not counted apart: {g.evidence('a', 'rel', 'b')}")
    c = Clock(); g = brain(c)
    g.reinforce("a", "rel", "b", 2.0)  # no episode: today's rule
    c.now += 365 * DAY
    check(abs(g.effective_weight("a", "rel", "b") - 0.5) < 1e-6, "a synapse reinforced without episodes lost today's floor")
    c = Clock(); g = brain(c)
    g._apply({"op": "weight", "src": "a", "rel": "rel", "dst": "b", "layer": G.LEARNED, "weight": 2.0, "peak": 2.0,
              "ts": c(), "seq": g.seq + 1})  # an old log: no counts
    c.now += 365 * DAY
    check(abs(g.effective_weight("a", "rel", "b") - 0.5) < 1e-6, "an old log without counts doesn't replay as today")
    d = tempfile.mkdtemp(prefix="dod-"); c = Clock()
    try:
        g = open_brain(d, clock=c, durable=False)
        for n in ("a", "b"):
            g.add_node(n, "thing", G.FACT)
        for ep in ("e1", "e2", "e3"):
            g.reinforce("a", "rel", "b", 0.5, episode=ep)
        g.log.close(); g = open_brain(d, clock=c, durable=False)
        check(g.evidence("a", "rel", "b") == {"+": 3, "-": 0}, f"counts lost on restart: {g.evidence('a', 'rel', 'b')}")
        compact(g, d); g.log.close(); g = open_brain(d, clock=c, durable=False)
        check(g.evidence("a", "rel", "b") == {"+": 3, "-": 0}, f"counts lost on compaction: {g.evidence('a', 'rel', 'b')}")
        cold = ColdStorage(d); snap = g.subgraph(["b"]); cold.put("b", snap); g.archive(["b"])
        g.restore(snap["nodes"], snap["edges"])
        check(g.evidence("a", "rel", "b") == {"+": 3, "-": 0}, f"counts lost in cold storage: {g.evidence('a', 'rel', 'b')}")
        g.log.close()
    finally:
        shutil.rmtree(d, ignore_errors=True)
probe("AC3", ac3)

if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems)); sys.exit(1)
PY

# 4. Suite green and grown; scripts run; README documents it.
out=$(python3 -m unittest discover -s tests -t tests 2>&1 | tail -3)
echo "$out" | grep -q "^OK" || fail "tests are not green: $out"
n=$(echo "$out" | grep -oE "Ran [0-9]+" | grep -oE "[0-9]+")
[ "${n:-0}" -gt 293 ] || fail "the suite didn't grow: ${n:-0} tests (base 293)"
python3 simulate.py >/dev/null 2>&1 || fail "simulate.py fails"
python3 demo.py >/dev/null 2>&1 || fail "demo.py fails"
grep -qiE "(5|five) distinct visits" README.md || fail "README.md doesn't document that long-term memory needs 5 distinct visits"

echo "DOD PASS"
