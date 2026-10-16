#!/usr/bin/env bash
# Definition of Done: the brain as an independent package with constraints at brain level (feature task, MVP task A).
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
BASE=6ed677b894ac238a9ef639f83207ede9f2966bac
fail() { echo "DOD FAIL: $*"; exit 1; }

# 0. Everything compiles.
python3 -W error -m compileall -q neurons usecases waiter_brain tests simulate.py demo.py >/dev/null 2>&1 \
  || fail "syntax errors (python3 -m compileall)"

# 1. The brain imports alone: no use case, no SDK.
out=$(python3 -I -c "
import sys
import neurons, neurons.graph, neurons.store, neurons.privacy, neurons.brain, neurons.constraints, neurons.suggest
bad = sorted(m for m in sys.modules if m.split('.')[0] in ('waiter_brain', 'usecases', 'anthropic'))
print('loaded: ' + ', '.join(bad) if bad else 'clean')" 2>&1) || fail "importing neurons failed: $out"
[ "$out" = "clean" ] || fail "importing neurons $out"

# 2. No brain module imports a use case or the SDK (AST, every file under neurons/).
python3 -I - <<'PY' || exit 1
import ast, glob, sys
problems = []
for path in sorted(glob.glob("neurons/*.py")):
    for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = [node.module]
        for n in names:
            if n.split(".")[0] in ("waiter_brain", "usecases", "anthropic"):
                problems.append(f"{path}: imports {n}")
if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems)); sys.exit(1)
PY

# 3. Packaged on its own.
[ -f pyproject.toml ] || fail "pyproject.toml does not exist"
grep -q '"neurons"' pyproject.toml || fail "pyproject.toml does not package neurons"
grep -q 'waiter_brain\|usecases' pyproject.toml && fail "pyproject.toml packages a use case"

# 4. Brain tests: on a fake domain, green, without loading the waiter, covering the required cases.
[ -d tests/brain ] || fail "tests/brain does not exist"
grep -rliE 'restaurant|menu|dish|allergen|waiter' tests/brain/*.py && fail "tests/brain mentions the restaurant"
for t in test_import_loads_no_use_case test_replay_rebuilds_identical_brain test_torn_final_line_is_ignored \
         test_events_after_a_snapshot_are_replayed test_protection_is_read_from_the_graph \
         test_constraint_vetoes_despite_maximum_learned_weight test_action_is_refused_by_a_constraint \
         test_recheck_reports_a_commitment_a_new_record_forbids test_suggestion_type_is_reserved \
         test_vetoed_candidate_is_never_recorded; do
  grep -rq "def $t\b" tests/brain/ || fail "tests/brain lacks $t"
done
out=$(python3 -I -c "
import sys, unittest
suite = unittest.defaultTestLoader.discover('tests/brain', top_level_dir='.')
r = unittest.TextTestRunner(verbosity=0).run(suite)
loaded = sorted(m for m in sys.modules if m.split('.')[0] in ('waiter_brain', 'usecases'))
print('tests', r.testsRun, 'ok' if r.wasSuccessful() else 'FAILED', 'loaded', loaded)" 2>&1 | tail -1)
echo "$out" | grep -q " ok loaded \[\]$" || fail "tests/brain: $out"
echo "$out" | grep -qE "^tests ([2-9][0-9]|[1-9][0-9]{2,}) " || fail "tests/brain has too few tests: $out"

# 5. Constraints are the brain's.
grep -qi allergen neurons/graph.py && fail "neurons/graph.py still holds an allergen rule"
[ -f usecases/waiter/allergens.py ] || fail "usecases/waiter/allergens.py does not exist"
grep -q "Constraint" usecases/waiter/allergens.py || fail "the allergen guard is not registered as a Constraint"
grep -q "safety\|allergens\|is_safe\|conflicts" waiter_brain/recommender.py && fail "recommender still calls the guard by name"
# With the constraint unregistered, nothing else stops an unsafe suggestion, order or late-declared allergy.
out=$(python3 -I -c "
from waiter_brain.graph import Graph
from waiter_brain.waiter import Waiter
w = Waiter(Graph(), constraints=[])
vid = w.open_visit(1).visit_id
w.handle(vid, 'I am allergic to nuts')
w.handle(vid, 'A ribeye steak please')
r = w.handle(vid, 'Recommend a dessert')
print('suggest', 'Brownie' in r.text)
r = w.handle(vid, 'The chocolate brownie please')
print('act', 'Chocolate Brownie' in r.text and 'sorry' not in r.text.lower())
g = Graph(); w2 = Waiter(g, constraints=[])
v2 = w2.open_visit(2).visit_id
w2.handle(v2, 'No allergies')
w2.handle(v2, 'The pear salad please')
r = w2.handle(v2, 'Oh wait, I am allergic to nuts')
print('recheck', 'cancelled' not in r.text and w2.bill(v2)['total'] > 0)" 2>&1)
for m in suggest act recheck; do
  echo "$out" | grep -q "^$m True$" || fail "the $m moment does not go through the brain: $out"
done

# 6. Behaviour unchanged: pinned tests byte-identical and green, whole suite green, demo learns the same synapses.
changed=$(git diff --name-only "$BASE" -- tests/test_safety.py tests/test_allergy_greeting.py tests/test_kitchen.py \
          simulate.py demo.py requirements.txt .claude)
[ -z "$changed" ] || fail "pinned files changed: $changed"
out=$(python3 -m unittest discover -s tests -t tests 2>&1 | tail -3)
echo "$out" | grep -q "^OK" || fail "tests are not green: $out"
n=$(echo "$out" | sed -nE 's/^Ran ([0-9]+) tests.*/\1/p')
[ "${n:-0}" -ge 193 ] || fail "expected at least 193 tests, ran ${n:-0}"
python3 demo.py 2>&1 | grep -E '^\s+-> item:' | diff - .harness/expected_demo_learned.txt >/dev/null \
  || fail "demo.py learned different synapses than at Base (see .harness/expected_demo_learned.txt)"
python3 simulate.py >/dev/null 2>&1 || fail "simulate.py failed"

# 7. Brains on disk keep working: the upgrade test exists and the suite above ran it.
grep -q "def test_base_brain_wakes_up_with_the_protection_seeded_once" tests/test_crud.py \
  || fail "tests/test_crud.py lacks test_base_brain_wakes_up_with_the_protection_seeded_once"

# 8. Documented.
grep -q "neurons/" README.md || fail "README.md project layout does not show neurons/"
grep -q "usecases/waiter" README.md || fail "README.md project layout does not show usecases/waiter"

echo "DOD PASS"
