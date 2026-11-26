#!/usr/bin/env bash
# Definition of Done: outcome evidence on learned answers. Fails on Base f8769fa, passes when done. Under 2 minutes.
set -euo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"

BASE=f8769fa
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
case "$(uname -s)" in MINGW*|MSYS*|CYGWIN*) sep=';' ;; *) sep=':' ;; esac
export PYTHONPATH=".${sep}tests"

# 1. Scope guard (AC6): guarded paths unchanged in commits, working tree and index; no existing test edited.
guarded=(neurons clients infra deploy apps examples)
git diff --quiet "$BASE" HEAD -- "${guarded[@]}" || fail "guarded paths changed in commits since $BASE"
git diff --quiet -- "${guarded[@]}" || fail "guarded paths changed in the working tree"
git diff --cached --quiet -- "${guarded[@]}" || fail "guarded paths changed in the index"
[ -z "$(git ls-files --others --exclude-standard -- "${guarded[@]}")" ] || fail "untracked files under guarded paths"
# Existing tests may only gain lines (appended tests), never lose or change one.
for f in $(git ls-tree -r --name-only "$BASE" -- tests); do
  [ -f "$f" ] || fail "existing test file $f was removed"
  removed=$(git diff --numstat "$BASE" -- "$f" | awk '{print $2}')
  [ -z "$removed" ] || [ "$removed" = 0 ] || fail "existing test file $f had $removed line(s) removed or changed"
done

# 2. Files exist.
for f in waiter_brain/stats.py tests/test_answer_outcomes.py; do
  [ -f "$f" ] || fail "$f is missing"
done

# 3. Tests: the new module (at least 20 tests) and every existing consult, server and MCP test touching it.
count=$("$python_bin" -c "import unittest; print(unittest.defaultTestLoader.loadTestsFromName('test_answer_outcomes').countTestCases())") \
  || fail "tests/test_answer_outcomes.py does not load"
[ "$count" -ge 20 ] || fail "test_answer_outcomes has $count tests, needs at least 20"
"$python_bin" -m unittest -q test_answer_outcomes test_consult_learn test_waiter_consult brain.test_waiter_consult \
  server.test_consult_learn server.test_consult server.test_waiter_mcp server.test_mcp || fail "unit tests fail"

# 4. Behavioural probes through the public API, independent of the task's tests (AC1 to AC5).
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
"$python_bin" - "$work" <<'PY' || exit 1
import json, os, random, sys
from waiter_brain.answer_memory import AnswerMemory
from waiter_brain.consult import brunchit_consult
from waiter_brain import consult_api
from neurons.trust import NEGATIVE_WINDOW
from examples.pilot.report import clopper_pearson_upper
from waiter_brain.stats import clopper_pearson_upper as cp

work = sys.argv[1]
SEED = os.path.join("docs", "brunchit-waiter-menu.json")
Q = "What is the Croque Madame?"
def die(msg): sys.exit(f"DOD FAIL: {msg}")

class Clock:
    def __init__(self): self.t = 1_800_000_000.0
    def __call__(self): return self.t

def session(path, clock, **kw):
    return brunchit_consult(SEED, resolver=lambda req: "resolver answer", clock=clock,
                            answers=AnswerMemory(path, clock=clock), **kw)

def ask(s):
    return s.handle(s.open("4").visit_id, Q)

def entry(s, key):
    rows = [a for a in s.learned_answers() if a["key"] == key]
    if not rows: die(f"learned_answers() lacks {key}")
    return rows[-1]

# AC1: counters persist and replay.
clock = Clock(); path = os.path.join(work, "a.jsonl")
s = session(path, clock)
key = ask(s).learn_key
if not key: die("the probe question is not learnable")
s.learn(key, "A toasted sandwich.")
for _ in range(3):
    c = ask(s)
    if (c.outcome, c.reason) != ("HIT", "learned-answer"): die("learned answer not served")
r = s.outcome(key, "e1", "confirmed", "guest")
for field in ("served", "confirmed", "wrong", "state"):
    if field not in r: die(f"outcome() result lacks '{field}'")
before = {k: entry(s, key)[k] for k in ("served", "confirmed", "wrong", "last_served", "state")}
if (before["served"], before["confirmed"], before["wrong"], before["state"]) != (3, 1, 0, "live"):
    die(f"counters after 3 serves and 1 confirm are {before}")
s2 = session(path, clock)
after = {k: entry(s2, key)[k] for k in before}
if after != before: die(f"counters differ after restart: {before} vs {after}")
if s.outcome(key, "e1", "confirmed", "guest")["confirmed"] != 1: die("replayed event_id counted twice")
try:
    s.outcome(key, "e1", "wrong", "guest"); die("conflicting replay of an event_id accepted")
except KeyError:
    die("conflicting replay raised KeyError, expected a conflict error")
except Exception:
    pass

# AC1: a pre-change log loads with zero counters.
old = os.path.join(work, "old.jsonl")
with open(old, "w", encoding="utf-8") as fh:
    fh.write(json.dumps({"key": key, "text": "Old answer.", "fingerprint": "x", "source": "host",
                         "learned_at": 1.0}) + "\n")
    fh.write('{"key": "torn')
e = entry(session(old, Clock()), key)
if (e["served"], e["confirmed"], e["wrong"], e["state"]) != (0, 0, 0, "live"): die(f"pre-change entry loads as {e}")

# AC3: staff correction withdraws; the question becomes learnable again; re-learn starts at zero.
s.outcome(key, "e2", "wrong", "staff")
e = entry(s, key)
if (e["state"], e.get("withdrawn_reason")) != ("withdrawn", "staff-correction"): die(f"staff wrong gave {e}")
c = ask(s)
if c.outcome != "MISS" or c.learn_key != key: die("a withdrawn answer is still served or not learnable")
try:
    s.outcome(key, "e3", "confirmed", "guest")
    die("outcome on a withdrawn entry accepted")
except KeyError:
    pass
s.learn(key, "A better answer.")
e = entry(s, key)
if (e["served"], e["confirmed"], e["wrong"], e["state"]) != (0, 0, 0, "live"): die(f"re-learned entry is {e}")

# AC3: net-wrong and the two-wrong window.
s.outcome(key, "n1", "confirmed", "guest"); s.outcome(key, "n2", "wrong", "guest")
if entry(s, key)["state"] != "live": die("1 confirmed, 1 wrong withdrew (net wrong is 0)")
s.outcome(key, "n3", "confirmed", "guest"); s.outcome(key, "n4", "confirmed", "guest")
clock.t += NEGATIVE_WINDOW / 2
s.outcome(key, "n5", "wrong", "guest")
e = entry(s, key)
if (e["state"], e.get("withdrawn_reason")) != ("withdrawn", "two-wrong-in-window"): die(f"two wrongs in window gave {e}")

# AC4 and AC5: audit with a seeded RNG; disagree path; metrics.
class Auditor:
    def __init__(self, agree): self.agree, self.calls = agree, 0
    def __call__(self, req):
        if set(req) != {"question", "learned_answer", "context_slice"}: die(f"auditor got {sorted(req)}")
        self.calls += 1
        return {"agree": self.agree, "answer": "audited answer"}

clock = Clock(); aud = Auditor(True)
s = session(os.path.join(work, "b.jsonl"), clock, auditor=aud, rng=random.Random(7))
key = ask(s).learn_key; s.learn(key, "A toasted sandwich.")
hits = [ask(s) for _ in range(200)]
if any(h.outcome != "HIT" for h in hits): die("agreeing audit turned a HIT into a MISS")
audited = [h for h in hits if getattr(h, "audited", False)]
if not audited or any(h.llm_calls != 1 for h in audited): die("audited HITs must report llm_calls=1")
if aud.calls != len(audited): die("auditor calls and audited turns differ")
if not (10 <= aud.calls <= 40): die(f"{aud.calls} audits in 200 hits; the formula floors at 5% after early decay")
mt = consult_api.consult_metrics(s)
for k in ("audits", "audit_disagreements", "answers_withdrawn", "outcomes_confirmed", "outcomes_wrong",
          "wrong_rate", "wrong_rate_upper_95", "total_llm_calls", "hit_rate", "answer_hits", "answers_learned"):
    if k not in mt: die(f"metrics lack '{k}'")
if mt["audits"] != aud.calls or mt["outcomes_confirmed"] != aud.calls: die("audit agreements not counted as confirmed")
if mt["total_llm_calls"] < 1 + aud.calls: die("total_llm_calls excludes audit calls")
if abs(mt["wrong_rate_upper_95"] - clopper_pearson_upper(0, aud.calls)) > 1e-9: die("upper bound differs from the pilot")
for w, n in ((0, 0), (0, 5), (1, 10), (3, 40), (7, 7)):
    if abs(cp(w, n) - clopper_pearson_upper(w, n)) > 1e-9: die(f"stats.clopper_pearson_upper({w},{n}) differs")

clock = Clock(); bad = Auditor(False)
s = session(os.path.join(work, "c.jsonl"), clock, auditor=bad, rng=random.Random(1))
key = ask(s).learn_key; s.learn(key, "A wrong answer.")
c = ask(s)  # confirmed == 0, so the audit probability is 1
if (c.outcome, c.reason, c.answer, c.llm_calls) != ("MISS", "audit-disagreement", "audited answer", 1):
    die(f"disagreeing audit gave {(c.outcome, c.reason, c.answer, c.llm_calls)}")
e = entry(s, key)
if (e["state"], e.get("withdrawn_reason")) != ("withdrawn", "net-wrong"): die(f"audit disagreement gave {e}")
mt = consult_api.consult_metrics(s)
if (mt["audit_disagreements"], mt["outcomes_wrong"], mt["answers_withdrawn"], mt["answers_learned"]) != (1, 1, 1, 0):
    die(f"metrics after a disagreement: {mt}")
if mt["wrong_rate"] != 1.0: die("wrong_rate after one wrong outcome is not 1.0")

# AC4: allergen and menu-fact turns are never audited.
for text in ("Does the Croque Madame have gluten?", "How much is the Croque Madame?"):
    c = s.handle(s.open("4").visit_id, text)
    if getattr(c, "audited", False): die(f"'{text}' was audited")
if bad.calls != 1: die("the auditor was called outside learned-answer hits")
PY

# AC2: wire surfaces registered.
grep -q '/consult/outcome' waiter_brain/server.py || fail "server has no /consult/outcome route"
grep -q 'waiter_consult_outcome' waiter_brain/mcp.py || fail "MCP has no waiter_consult_outcome tool"
grep -q 'def consult_outcome' waiter_brain/consult_api.py || fail "consult_api has no consult_outcome"

# 5. Docs (AC6).
for doc in docs/FUNCTIONAL-DOCUMENTATION.md README.md; do
  for term in '/consult/outcome' 'staff-correction' 'net-wrong' 'two-wrong-in-window' 'wrong_rate_upper_95' 'audit'; do
    grep -q -- "$term" "$doc" || fail "$doc does not mention '$term'"
  done
done
grep -qiE 'proposal 1.*implemented|implemented.*proposal 1|Status: implemented' docs/LESSONS_FROM_MEMORY_PROJECTS.md \
  || fail "docs/LESSONS_FROM_MEMORY_PROJECTS.md does not mark proposal 1 as implemented"

echo "DOD PASS"
