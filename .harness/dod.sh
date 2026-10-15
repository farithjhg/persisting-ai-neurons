#!/usr/bin/env bash
# Definition of Done: brain-server task 1 (neurons package + brain-only tests + episode API / resolution memory design).
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
BASE=6ed677b894ac238a9ef639f83207ede9f2966bac
DOC=docs/BRAIN_SERVER_DESIGN.md
ADR=docs/adr/0001-episode-api-contract.md
fail() { echo "DOD FAIL: $*"; exit 1; }

# AC1. The brain imports alone: files exist, nothing from waiter_brain or a third party is loaded, AST agrees.
for f in neurons/__init__.py neurons/graph.py neurons/store.py neurons/privacy.py pyproject.toml; do
  [ -f "$f" ] || fail "$f does not exist"
done
grep -q 'name *= *"neurons"' pyproject.toml || fail "pyproject.toml does not declare the neurons package"
python3 -I - <<'PY' || exit 1
import ast, glob, sys
sys.path.insert(0, ".")
import neurons.graph, neurons.store, neurons.privacy  # noqa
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
                continue  # relative: inside neurons
            names = [node.module.split(".")[0]] if node.module else []
        for n in names:
            if n != "neurons" and n not in sys.stdlib_module_names:
                problems.append(f"{path} imports {n}")
if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems)); sys.exit(1)
PY

# AC2. Brain-only tests: enough of them, in a process where the waiter, the restaurant and the SDK can't be imported.
[ -d tests/brain ] || fail "tests/brain does not exist"
files=$(ls tests/brain/test_*.py 2>/dev/null | wc -l)
[ "$files" -ge 3 ] || fail "tests/brain has $files test files, expected at least 3"
n=$(cat tests/brain/test_*.py | grep -c "def test_")
[ "$n" -ge 20 ] || fail "tests/brain has $n tests, expected at least 20"
if grep -l "helpers" tests/brain/*.py 2>/dev/null | grep -q .; then fail "tests/brain must not use tests/helpers.py"; fi
out=$(python3 - <<'PY' 2>&1 | tail -3
import sys, unittest
sys.modules.update({"waiter_brain.waiter": None, "waiter_brain.restaurant": None, "anthropic": None})
sys.path.insert(0, "tests")
suite = unittest.defaultTestLoader.discover("tests/brain", top_level_dir="tests")
res = unittest.TextTestRunner(verbosity=0).run(suite)
sys.exit(0 if res.wasSuccessful() and res.testsRun >= 20 else 1)
PY
)
echo "$out" | grep -q "^OK" || fail "brain-only tests are not green in isolation: $out"

# AC3. Nothing else moves: full suite green, every base test still present, shims only, identity holds.
out=$(python3 -m unittest discover -s tests -t tests 2>&1 | tail -3)
echo "$out" | grep -q "^OK" || fail "tests are not green: $out"
ran=$(echo "$out" | sed -n 's/^Ran \([0-9]*\) tests.*/\1/p')
[ "${ran:-0}" -ge 213 ] || fail "expected at least 213 tests, ran ${ran:-0}"
missing=$(for f in $(git ls-tree --name-only "$BASE" tests/ | grep '\.py$'); do
  git show "$BASE:$f" | grep -o "def test_[a-zA-Z0-9_]*" | sort -u | while read -r t; do
    grep -q "$t\b" "$f" 2>/dev/null || echo "$f: $t"; done; done)
[ -z "$missing" ] || fail "pre-existing tests missing or renamed: $missing"
changed=$( { git diff --name-only "$BASE" -- waiter_brain simulate.py demo.py requirements.txt;
             git ls-files --others --exclude-standard -- waiter_brain simulate.py demo.py; } | sort -u \
           | grep -vxE 'waiter_brain/(__init__|graph|store|privacy)\.py')
[ -z "$changed" ] || fail "code changed outside the allowed files: $changed"
for f in graph store privacy; do
  lines=$(grep -cv -e '^[[:space:]]*$' -e '^[[:space:]]*#' "waiter_brain/$f.py")
  [ "$lines" -le 15 ] || fail "waiter_brain/$f.py is not a shim ($lines code lines, at most 15)"
done
python3 - <<'PY' || exit 1
import ast, sys
sys.path.insert(0, ".")
import neurons.graph, neurons.store, neurons.privacy, waiter_brain, waiter_brain.graph, waiter_brain.store, waiter_brain.privacy
checks = [waiter_brain.graph.Graph is neurons.graph.Graph, waiter_brain.store.open_brain is neurons.store.open_brain,
          waiter_brain.privacy.mask is neurons.privacy.mask, waiter_brain.Graph is neurons.graph.Graph,
          waiter_brain.open_brain is neurons.store.open_brain,
          waiter_brain.graph.edge_key is neurons.graph.edge_key, waiter_brain.store.compact is neurons.store.compact]
if not all(checks):
    print("DOD FAIL: waiter_brain shims do not re-export the neurons objects:", checks); sys.exit(1)
tree = ast.parse(open("waiter_brain/__init__.py", encoding="utf-8").read())
for node in ast.walk(tree):
    if isinstance(node, ast.ImportFrom) and node.module and node.module.split(".")[0] in ("waiter", "restaurant", "nlu", "llm"):
        print("DOD FAIL: waiter_brain/__init__.py still imports the use case:", node.module); sys.exit(1)
if "waiter_brain.waiter" in sys.modules:
    print("DOD FAIL: importing waiter_brain still loads waiter_brain.waiter"); sys.exit(1)
PY

# AC4-AC5. The design document: sections, Jira line, no placeholders, length, citations, required content.
[ -f "$DOC" ] || fail "$DOC does not exist"
head -5 "$DOC" | grep -q '^Jira: ' || fail "$DOC has no Jira line under the title"
for h in "## Summary" "## Context" "## Episode API" "## Resolution memory" "## Constraints and privacy" \
         "## Worked examples" "## Guardrail notices" "## Next tasks"; do
  grep -qxF "$h" "$DOC" || fail "missing section: $h"
done
grep -nE 'TODO|TBD|<<FILL|XXX' "$DOC" && fail "placeholder text left in $DOC"
words=$(wc -w < "$DOC")
[ "$words" -ge 2500 ] && [ "$words" -le 8000 ] || fail "word count $words outside 2500-8000"
python3 -I - "$DOC" "$ADR" <<'PY' || exit 1
import os, re, sys
doc = open(sys.argv[1], encoding="utf-8").read()
problems = []
for path, line in re.findall(r"([\w./-]+\.(?:py|md|txt|json|sh|toml)):(\d+)", doc):
    if not os.path.isfile(path):
        problems.append(f"cited file {path} does not exist")
    elif not 1 <= int(line) <= sum(1 for _ in open(path, encoding="utf-8")):
        problems.append(f"{path}:{line} is past the end of the file")
if len(re.findall(r"[\w./-]+\.py:\d+", doc)) < 15:
    problems.append("fewer than 15 path:line citations of the code")
def sect(name):
    return doc.split(f"\n## {name}\n", 1)[1].split("\n## ", 1)[0] if f"\n## {name}\n" in doc else ""
api = sect("Episode API")
for op in ("open", "advance", "record", "suggest", "commit", "close"):
    if not re.search(rf"\b{op}\b", api):
        problems.append(f"Episode API does not define the operation '{op}'")
for need, pat in [("HTTP routes", r"POST\s+/v\d+/"), ("bearer authentication", r"Authorization: Bearer"),
                  ("a versioning rule", r"[Vv]ersion"), ("error codes", r"\b401\b.*\b409\b|\b409\b.*\b401\b"),
                  ("idempotency", r"[Ii]dempoten"), ("timeouts", r"[Tt]imeout"),
                  ("the use-case callbacks", r"constraints.*candidates.*outcomes|outcomes.*constraints")]:
    if not re.search(pat, api, re.S):
        problems.append(f"Episode API lacks {need}")
mem = sect("Resolution memory")
for need, pat in [("the learned relation", r"solved_by"), ("decay or forgetting", r"[Dd]ecay|[Ff]orget"),
                  ("masked text only", r"mask"), ("constraints beat it", r"[Cc]onstraint")]:
    if not re.search(pat, mem):
        problems.append(f"Resolution memory lacks {need}")
ex = sect("Worked examples")
if not (re.search(r"[Ww]aiter", ex) and re.search(r"[Tt]utor|second use case", ex)):
    problems.append("Worked examples must cover the waiter and a second use case")
gn = sect("Guardrail notices")
for rule in ("ARCH-DEC-01", "ARCH-SEC-01", "ARCH-SEC-04"):
    if rule not in gn:
        problems.append(f"Guardrail notices lack {rule}")
# AC6. The ADR.
adr = sys.argv[2]
if not os.path.isfile(adr):
    problems.append(f"{adr} does not exist")
else:
    a = open(adr, encoding="utf-8").read()
    for need in ("Status: proposed", "Deciders:", "ARCH-DEC-01", "## Context", "## Decision", "## Door classification",
                 "## Alternatives considered", "## Accepted risk", "## Revisit trigger"):
        if need not in a:
            problems.append(f"ADR lacks '{need}'")
    if re.search(r"TODO|TBD|<<FILL|<[A-Za-z -]+>", a):
        problems.append("ADR has placeholder text")
if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems)); sys.exit(1)
PY
grep -q "BRAIN_SERVER_DESIGN.md" README.md || fail "README.md does not link the design"
grep -q "docs/adr/0001-episode-api-contract.md" README.md || fail "README.md does not link the ADR"
grep -q "neurons/" README.md || fail "README.md does not show the neurons package"

echo "DOD PASS"
