#!/usr/bin/env bash
# Definition of Done: brain-server task 2 (T1 of docs/BRAIN_SERVER_DESIGN.md): constraints as data.
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
BASE=7b758b054a9a7d9ee0dc239459e1f96235590991
fail() { echo "DOD FAIL: $*"; exit 1; }
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT

# AC1/AC3/AC4. The new modules and tests exist; the graph has the primitives and no allergen rule.
for f in neurons/constraints.py neurons/suggest.py tests/brain/test_constraints.py tests/test_safety_rules.py; do
  [ -f "$f" ] || fail "$f does not exist"
done
grep -qi "allergen" neurons/graph.py && fail "neurons/graph.py still holds an allergen rule"
grep -q "def paths(self, start, rels, layer" neurons/graph.py || fail "Graph.paths has no layer argument"
grep -q "RESERVED_TYPES" neurons/graph.py || fail "neurons/graph.py has no reserved node types"

# The brain still imports alone: nothing from waiter_brain or a third party, by sys.modules and by AST.
python3 -I - <<'PY' || exit 1
import ast, glob, sys
sys.path.insert(0, ".")
import neurons.graph, neurons.store, neurons.privacy, neurons.constraints, neurons.suggest  # noqa
bad = sorted(m for m in sys.modules if m.startswith("waiter_brain") or m.split(".")[0] == "anthropic")
if bad:
    print("DOD FAIL: importing neurons loaded", bad); sys.exit(1)
problems = []
for path in sorted(glob.glob("neurons/*.py")):
    for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name.split(".")[0] for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                continue
            names = [node.module.split(".")[0]] if node.module else []
        for n in names:
            if n != "neurons" and n not in sys.stdlib_module_names:
                problems.append(f"{path} imports {n}")
if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems)); sys.exit(1)
PY

# AC1-AC5, static and seeded facts: the three shapes, the reserved type, the layered walk, the waiter's rule and
# protection at knowledge version 4, and the three waiter methods deciding through the brain.
python3 - <<'PY' || exit 1
import ast, sys
sys.path.insert(0, ".")
from neurons import constraints, suggest
from neurons.graph import EPISODIC, FACT, LEARNED, Graph, ProtectedError, ReservedTypeError
problems = []
if sorted(constraints.SHAPES) != ["path_hits_record", "path_misses_fact", "reply_omits_fact"]:
    problems.append(f"SHAPES is {sorted(constraints.SHAPES)}")
g = Graph()
try:
    g.add_node("x", suggest.SUGGESTION_TYPE, EPISODIC)
    problems.append("add_node created a suggestion neuron without going through suggest")
except ReservedTypeError:
    pass
for n in ("a", "b", "c"):
    g.add_node(n, "thing", FACT)
g.add_edge("a", "r", "b", FACT)
g.add_edge("b", "s", "c", LEARNED)
if g.paths("a", ["r", "s"], layer=FACT) != [] or g.paths("a", ["r", "s"]) != [["a", "b", "c"]]:
    problems.append("paths(layer=FACT) still follows a LEARNED edge, or paths() without a layer no longer follows it")
from waiter_brain import restaurant
from waiter_brain.waiter import Waiter
w = Waiter(Graph())
if restaurant.KNOWLEDGE_VERSION < 4:
    problems.append(f"KNOWLEDGE_VERSION is {restaurant.KNOWLEDGE_VERSION}, expected 4 or more")
rules = w.g.find(type="constraint", layer=FACT, shape="path_hits_record")
if not any(r.props.get("paths") == [["contains", "has_allergen"], ["has_allergen"]]
           and r.props.get("record") == "declares_allergy" for r in rules):
    problems.append("the waiter seeds no path_hits_record constraint with both allergen paths over declares_allergy")
prot = w.g.find(type="protection", layer=FACT)
if not any(p.props.get("type") == "allergen" and p.props.get("rel") == "has_allergen" for p in prot):
    problems.append("the waiter seeds no protection neuron for allergens linked by has_allergen")
try:
    w.g.delete_node("allergen:nuts", cascade=True)
    problems.append("an allergen linked to food was deleted")
except ProtectedError:
    pass
tree = ast.parse(open("waiter_brain/waiter.py", encoding="utf-8").read())
calls = {}
for node in ast.walk(tree):
    if isinstance(node, ast.FunctionDef) and node.name in ("_place", "_declare", "_suggest_item"):
        names = set()
        for sub in ast.walk(node):
            if isinstance(sub, ast.Call):
                f = sub.func
                names.add(f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", ""))
        calls[node.name] = names
for name, must, must_not in [("_place", "check", {"conflicts", "is_safe"}), ("_declare", "recheck", {"conflicts", "is_safe"}),
                             ("_suggest_item", "record", {"conflicts", "is_safe", "add_node"})]:
    got = calls.get(name)
    if got is None:
        problems.append(f"Waiter.{name} not found")
    elif must not in got or got & must_not:
        problems.append(f"Waiter.{name} calls {sorted(got & must_not)} and {'does' if must in got else 'does not'} call {must}")
if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems)); sys.exit(1)
PY

# AC6 (must not change). Only the allowed files differ from the base; the safety tests and the fake seed are intact.
changed=$( { git diff --name-only "$BASE" -- waiter_brain neurons simulate.py demo.py requirements.txt pyproject.toml;
             git ls-files --others --exclude-standard -- waiter_brain neurons simulate.py demo.py; } | sort -u \
           | grep -vxE 'waiter_brain/(waiter|restaurant)\.py|neurons/(graph|__init__|constraints|suggest)\.py')
[ -z "$changed" ] || fail "code changed outside the allowed files: $changed"
git diff --quiet "$BASE" -- tests/test_safety.py tests/test_kitchen.py tests/test_allergy_greeting.py tests/test_crud.py \
  || fail "a pre-existing safety test file changed"
git show "$BASE:tests/brain/fakes.py" > "$TMP/fakes_base.py"
python3 - "$TMP/fakes_base.py" <<'PY' || exit 1
import ast, sys
def fn(path, name):
    src = open(path, encoding="utf-8").read()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_source_segment(src, node)
if fn(sys.argv[1], "seed") != fn("tests/brain/fakes.py", "seed"):
    print("DOD FAIL: tests/brain/fakes.py seed() changed"); sys.exit(1)
PY
missing=$(for f in $(git ls-tree -r --name-only "$BASE" tests/ | grep '\.py$'); do
  git show "$BASE:$f" | grep -o "def test_[a-zA-Z0-9_]*" | sort -u | while read -r t; do
    grep -q "$t\b" "$f" 2>/dev/null || echo "$f: $t"; done; done)
[ -z "$missing" ] || fail "pre-existing tests missing or renamed: $missing"

# AC1-AC4. Brain-only tests, in a process where the waiter, the restaurant and the SDK can't be imported.
n=$(grep -c "def test_" tests/brain/test_constraints.py)
[ "$n" -ge 12 ] || fail "tests/brain/test_constraints.py has $n tests, expected at least 12"
if grep -l "helpers" tests/brain/*.py 2>/dev/null | grep -q .; then fail "tests/brain must not use tests/helpers.py"; fi
out=$(python3 - <<'PY' 2>&1 | tail -3
import sys, unittest
sys.modules.update({"waiter_brain.waiter": None, "waiter_brain.restaurant": None, "anthropic": None})
sys.path.insert(0, "tests")
suite = unittest.defaultTestLoader.discover("tests/brain", top_level_dir="tests")
res = unittest.TextTestRunner(verbosity=0).run(suite)
sys.exit(0 if res.wasSuccessful() and res.testsRun >= 59 else 1)
PY
)
echo "$out" | grep -q "^OK" || fail "brain-only tests are not green in isolation (or fewer than 59): $out"

# AC6. Full suite green with every base test present.
out=$(python3 -m unittest discover -s tests -t tests 2>&1 | tail -3)
echo "$out" | grep -q "^OK" || fail "tests are not green: $out"
ran=$(echo "$out" | sed -n 's/^Ran \([0-9]*\) tests.*/\1/p')
[ "${ran:-0}" -ge 255 ] || fail "expected at least 255 tests, ran ${ran:-0}"

# AC2/AC6. Breaking each rule shape, or opening either layer, on purpose fails a safety test.
python3 - <<'PY' || exit 1
import io, sys, unittest
sys.path.insert(0, "."); sys.path.insert(0, "tests")
from neurons import constraints as C
from neurons.graph import EPISODIC
def run():
    loader = unittest.defaultTestLoader
    suite = unittest.TestSuite([loader.loadTestsFromName("test_safety"), loader.loadTestsFromName("brain.test_constraints")])
    return unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
base = run()
if not base.wasSuccessful() or base.testsRun < 20:
    print("DOD FAIL: the safety tests do not pass unmutated"); sys.exit(1)
problems = []
for name in ("path_hits_record", "path_misses_fact", "reply_omits_fact"):
    orig = C.SHAPES[name]
    C.SHAPES[name] = lambda *a, **k: []
    res = run()
    C.SHAPES[name] = orig
    if res.wasSuccessful():
        problems.append(f"neutering {name} fails no safety test")
orig = C._walk
C._walk = lambda g, start, rels: g.paths(start, rels)  # every layer
res = run(); C._walk = orig
if res.wasSuccessful():
    problems.append("an evaluator walking every layer fails no safety test")
orig = C._recorded
def every_layer(g, episode, rel):
    out = {e.dst for e in g.out(episode, rel)}
    out |= {m.dst for x in list(out) for m in g.out(x, "mentions")}
    return out
C._recorded = every_layer
res = run(); C._recorded = orig
if res.wasSuccessful():
    problems.append("an evaluator reading records from every layer fails no safety test")
if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems)); sys.exit(1)
PY

# AC6. Two scripted visits write the same non-FACT event stream on the base and here (ids, types, props, order).
cat > "$TMP/probe.py" <<'PY'
import json, sys
sys.path.insert(0, sys.argv[1])
from waiter_brain.graph import Graph
from waiter_brain.waiter import Waiter
class Clock:
    def __init__(self): self.t = 1_760_000_000.0
    def __call__(self): self.t += 1.0; return self.t
log = []
w = Waiter(Graph(log=log, clock=Clock()))
VISITS = [(3, ["Hello", "I'm allergic to nuts", "A cola please", "I'll have the chocolate brownie",
               "Is the pear salad safe for me?", "What would you recommend?", "No thanks", "I'll have the ribeye steak",
               "Can I see the desserts?", "The bill please"]),
          (4, ["No allergies", "We'll have the pear salad and a cola", "Oh wait, I'm allergic to nuts",
               "What do you recommend for dessert?", "Yes please", "The bill please"])]
for table, lines in VISITS:
    r = w.open_visit(table)
    for text in lines:
        w.handle(r.visit_id, text)
out = [{k: v for k, v in ev.items() if k not in ("ts", "seq")} for ev in log if ev.get("layer") != "fact"]
json.dump(out, sys.stdout, sort_keys=True)
PY
mkdir -p "$TMP/base" && git archive "$BASE" | tar -x -C "$TMP/base" || fail "could not extract the base"
python3 "$TMP/probe.py" "$TMP/base" > "$TMP/base.json" || fail "the probe fails on the base"
python3 "$TMP/probe.py" . > "$TMP/new.json" || fail "the probe fails here"
for needle in '"recommendation"' '"declares_allergy"' '"cancelled": true' '"ordered"'; do
  grep -q "$needle" "$TMP/new.json" || fail "the probe visits never wrote $needle"
done
cmp -s "$TMP/base.json" "$TMP/new.json" || fail "the probe visits write a different event stream than the base: $(python3 - "$TMP/base.json" "$TMP/new.json" <<'PY'
import json, sys
a, b = (json.load(open(p)) for p in sys.argv[1:])
for i, (x, y) in enumerate(zip(a, b)):
    if x != y:
        print(f"first difference at event {i}: base={x} new={y}"); break
else:
    print(f"lengths differ: base {len(a)} new {len(b)}")
PY
)"

# Step 5. README shows the new modules.
grep -q "constraints.py" README.md || fail "README.md does not show neurons/constraints.py"
grep -q "suggest.py" README.md || fail "README.md does not show neurons/suggest.py"

echo "DOD PASS"
