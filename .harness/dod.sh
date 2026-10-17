#!/usr/bin/env bash
# Definition of Done: phase 0, split the brain core out of the waiter (refactor task).
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
BASE=32fe19336773227b832a6337a5978fefdff3f63c
fail() { echo "DOD FAIL: $*"; exit 1; }

# AC1 (part). The three brain modules moved byte for byte.
[ -f neurons/__init__.py ] || fail "neurons/__init__.py does not exist"
for m in graph store privacy; do
  [ -f "neurons/$m.py" ] || fail "neurons/$m.py does not exist"
  git show "$BASE:waiter_brain/$m.py" | cmp -s - "neurons/$m.py" || fail "neurons/$m.py differs from waiter_brain/$m.py at Base"
  code=$(grep -cvE '^[[:space:]]*(#.*)?$' "waiter_brain/$m.py")
  [ "$code" -le 5 ] || fail "waiter_brain/$m.py should be a small alias, has $code non-blank lines"
done

# Scope: nothing else in the waiter, the scripts or the existing tests changed.
changed=$( { git diff --name-only "$BASE" -- waiter_brain simulate.py demo.py requirements.txt tests/helpers.py \
               'tests/test_*.py' .claude docs;
             git ls-files --others --exclude-standard -- waiter_brain 'tests/test_*.py' .claude docs; } \
           | grep -vxE 'waiter_brain/(__init__|graph|store|privacy)\.py' | sort -u)
[ -z "$changed" ] || fail "changed outside scope: $(echo $changed)"

# AC1-AC5: imports, aliases, public API, pyproject, brain tests.
python3 -I - <<'PY' || exit 1
import ast, glob, os, subprocess, sys, tomllib
root = os.getcwd()
problems = []

def fresh(code):
    r = subprocess.run([sys.executable, "-I", "-c", f"import sys; sys.path.insert(0, {root!r}); {code}"],
                       capture_output=True, text=True, cwd=root)
    return r.returncode, (r.stdout + r.stderr).strip()

def imports(path):
    for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
        if isinstance(node, ast.Import):
            for a in node.names:
                yield 0, a.name
        elif isinstance(node, ast.ImportFrom):
            yield node.level, node.module or ""

# AC1: neurons imports only the standard library and itself.
for path in sorted(glob.glob("neurons/*.py")):
    for level, name in imports(path):
        top = name.split(".")[0]
        if level == 0 and top != "neurons" and top not in sys.stdlib_module_names:
            problems.append(f"AC1: {path} imports {name}, not the standard library or neurons")

# AC2: importing neurons loads no waiter_brain module; waiter_brain.graph doesn't load the waiter; aliases.
rc, out = fresh("import neurons, neurons.graph, neurons.store, neurons.privacy; "
                "print(sorted(m for m in sys.modules if m.split('.')[0] == 'waiter_brain'))")
if rc or out != "[]":
    problems.append(f"AC2: importing neurons loads waiter_brain modules: {out}")
rc, out = fresh("import waiter_brain.graph; print('waiter_brain.waiter' in sys.modules)")
if rc or out != "False":
    problems.append(f"AC2: importing waiter_brain.graph loads waiter_brain.waiter: {out}")
rc, out = fresh("import neurons.graph, neurons.store, neurons.privacy, waiter_brain.graph, waiter_brain.store, "
                "waiter_brain.privacy, waiter_brain as w; "
                "print(all(getattr(w, m) is sys.modules['waiter_brain.' + m] is sys.modules['neurons.' + m] "
                "for m in ('graph', 'store', 'privacy')))")
if rc or out != "True":
    problems.append(f"AC2: waiter_brain.graph/store/privacy are not the neurons modules: {out}")

# AC3: public API unchanged.
rc, out = fresh(
    "import waiter_brain as w, neurons.graph as g, neurons.store as s; "
    "from waiter_brain import Graph, open_brain, Waiter, Reply, VisitClosed, FACT, EPISODIC, LEARNED; "
    "import waiter_brain.waiter as wa; "
    "ok = (w.__all__ == ['Graph', 'open_brain', 'Waiter', 'Reply', 'VisitClosed', 'FACT', 'EPISODIC', 'LEARNED'] "
    "and Graph is g.Graph and open_brain is s.open_brain and (FACT, EPISODIC, LEARNED) == (g.FACT, g.EPISODIC, g.LEARNED) "
    "and Waiter is wa.Waiter and Reply is wa.Reply and VisitClosed is wa.VisitClosed); print(ok)")
if rc or out != "True":
    problems.append(f"AC3: waiter_brain's public API changed: {out}")

# AC4: brain tests on a fake domain.
files = sorted(glob.glob("tests/brain/test_*.py"))
if not os.path.isfile("tests/brain/__init__.py") or not files:
    problems.append("AC4: tests/brain/ with __init__.py and test_*.py files is missing")
n_tests, used = 0, set()
for path in files:
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    n_tests += sum(isinstance(n, ast.FunctionDef) and n.name.startswith("test") for n in ast.walk(tree))
    for level, name in imports(path):
        if name.split(".")[0] == "waiter_brain":
            problems.append(f"AC4: {path} imports {name}")
        if name.startswith("neurons."):
            used.add(name.split(".")[1])
    for word in ("dish", "allergen", "menu", "Waiter", "restaurant"):
        if word in src and not path.endswith("test_imports.py"):
            problems.append(f"AC4: {path} mentions '{word}'; brain tests use a non-restaurant domain")
if n_tests < 12:
    problems.append(f"AC4: tests/brain/ has {n_tests} tests, expected at least 12")
for m in ("graph", "store", "privacy"):
    if m not in used:
        problems.append(f"AC4: no brain test imports neurons.{m}")
if not os.path.isfile("tests/brain/test_imports.py"):
    problems.append("AC4: tests/brain/test_imports.py (the import check) is missing")

# AC5: pyproject packages neurons only, no dependencies.
try:
    data = tomllib.load(open("pyproject.toml", "rb"))
    if data.get("project", {}).get("dependencies", []) != []:
        problems.append("AC5: pyproject.toml declares dependencies")
    if data.get("tool", {}).get("setuptools", {}).get("packages") != ["neurons"]:
        problems.append("AC5: pyproject.toml should package exactly ['neurons'] (tool.setuptools.packages)")
    if not data.get("project", {}).get("name"):
        problems.append("AC5: pyproject.toml has no project name")
except FileNotFoundError:
    problems.append("AC5: pyproject.toml does not exist")

if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems))
    sys.exit(1)
PY

# AC6: the 193 existing tests pass unchanged, then the brain tests, then the full suite.
old=$(cd tests && ls test_*.py | sed 's/\.py$//' | tr '\n' ' ')
out=$(cd tests && PYTHONPATH=.. python3 -m unittest $old 2>&1 | tail -3)
echo "$out" | grep -q "^Ran 193 tests" && echo "$out" | grep -q "^OK" || fail "existing tests: $(echo $out)"
out=$(python3 -m unittest discover -s tests/brain -t tests 2>&1 | tail -3)
echo "$out" | grep -q "^OK" || fail "brain tests: $(echo $out)"
out=$(python3 -m unittest discover -s tests -t tests 2>&1 | tail -3)
ran=$(echo "$out" | sed -n 's/^Ran \([0-9]*\) tests.*/\1/p')
echo "$out" | grep -q "^OK" && [ "${ran:-0}" -ge 205 ] || fail "full suite (expected OK and at least 205 tests): $(echo $out)"

echo "DOD PASS"
