#!/usr/bin/env bash
# Definition of Done: review of brain independence (document task).
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
BASE=39caf52e51755ce686686046d27886780edf81b3
DOC=docs/BRAIN_INDEPENDENCE.md
fail() { echo "DOD FAIL: $*"; exit 1; }

# 1. The review exists, with the required sections, no placeholders, sensible length.
[ -f "$DOC" ] || fail "$DOC does not exist"
for h in "## Summary" "## Method" "## Module inventory" "## Requirement-by-requirement" "## Target architecture" \
         "## A second use case" "## Changes needed"; do
  grep -qxF "$h" "$DOC" || fail "missing section: $h"
done
grep -nE 'TODO|TBD|<<FILL|XXX' "$DOC" && fail "placeholder text left in $DOC"
words=$(wc -w < "$DOC")
[ "$words" -ge 2000 ] && [ "$words" -le 7000 ] || fail "word count $words outside 2000-7000"

# 2-4. Requirements judged with evidence; modules classified with their real imports; a change for every gap.
python3 -I - "$DOC" <<'PY' || exit 1
import ast, glob, os, re, sys
doc = open(sys.argv[1], encoding="utf-8").read()
problems = []

def section(name):
    return doc.split(f"\n## {name}\n", 1)[1].split("\n## ", 1)[0] if f"\n## {name}\n" in doc else ""

def check_cites(label, text):
    for path, line in re.findall(r"([\w./-]+\.(?:py|md|txt|json|sh)):(\d+)", text):
        if not os.path.isfile(path):
            problems.append(f"{label}: cited file {path} does not exist")
        elif not 1 <= int(line) <= sum(1 for _ in open(path, encoding="utf-8")):
            problems.append(f"{label}: {path}:{line} is past the end of the file")

# Requirements
verdicts = ("IMPLEMENTED", "PARTIAL", "COUPLED", "MISSING")
reqs = section("Requirement-by-requirement")
changes = section("Changes needed")
for n in range(1, 20):
    rid = f"B{n:02d}"
    rows = [l for l in reqs.splitlines() if re.match(rf"^\|\s*{rid}\b", l)]
    if len(rows) != 1:
        problems.append(f"{rid}: expected exactly 1 table row, found {len(rows)}"); continue
    found = [v for v in verdicts if re.search(rf"\b{v}\b", rows[0])]
    if len(found) != 1:
        problems.append(f"{rid}: expected exactly one verdict, found {found or 'none'}"); continue
    if found[0] != "MISSING" and not re.search(r"[\w./-]+\.py:\d+", rows[0]):
        problems.append(f"{rid}: {found[0]} without a path:line citation")
    check_cites(rid, rows[0])
    if found[0] != "IMPLEMENTED":
        entry = re.search(rf"\b{rid}\b(.{{0,2000}})", changes, re.S)
        if not entry:
            problems.append(f"{rid}: {found[0]} but no entry under 'Changes needed'")
        elif not (re.search(r"[Ee]ffort", entry.group(0)) and re.search(r"[Rr]isk", entry.group(0))
                  and re.search(r"[\w/]+\.(?:py|md)", entry.group(0))):
            problems.append(f"{rid}: change entry lacks files, an effort or a risk estimate")

# Module inventory: one row per module, one class, imports equal to the real ones.
inv = section("Module inventory")
classes = ("BRAIN", "USE-CASE", "MIXED")
for path in sorted(glob.glob("waiter_brain/*.py")):
    mod = os.path.basename(path)[:-3]
    if mod == "__init__":
        continue
    rows = [l for l in inv.splitlines() if re.match(rf"^\|\s*`?waiter_brain/{mod}\.py`?\s*\|", l)]
    if len(rows) != 1:
        problems.append(f"inventory: expected 1 row for waiter_brain/{mod}.py, found {len(rows)}"); continue
    cells = [c.strip() for c in rows[0].strip().strip("|").split("|")]
    found = [c for c in classes if re.search(rf"(?<![\w-]){c}(?![\w-])", rows[0])]
    if len(found) != 1:
        problems.append(f"inventory {mod}: expected exactly one class, found {found or 'none'}")
    real = set()
    for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
        if isinstance(node, ast.ImportFrom) and node.level == 1:
            if node.module:
                real.add(node.module.split(".")[0])
            else:
                real.update(a.name for a in node.names)
    m = re.search(r"imports:\s*([^|]*)", rows[0])
    if not m:
        problems.append(f"inventory {mod}: no 'imports:' list"); continue
    claimed = {w for w in re.findall(r"[a-z_]+", m.group(1)) if w != "none"}
    if claimed != real:
        problems.append(f"inventory {mod}: imports claimed {sorted(claimed)}, code has {sorted(real)}")
    check_cites(f"inventory {mod}", rows[0])
if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems)); sys.exit(1)
PY

# 5. Linked, no code or test changed, suite green.
grep -q "BRAIN_INDEPENDENCE.md" README.md || fail "README.md does not link the review"
changed=$( { git diff --name-only "$BASE" -- waiter_brain tests simulate.py demo.py requirements.txt .claude;
             git ls-files --others --exclude-standard -- waiter_brain tests simulate.py demo.py .claude; } | sort -u)
[ -z "$changed" ] || fail "code changed (out of scope): $changed"
out=$(python3 -m unittest discover -s tests -t tests 2>&1 | tail -3)
echo "$out" | grep -q "^OK" || fail "tests are not green: $out"
echo "$out" | grep -q "Ran 193 tests" || fail "expected 193 tests: $out"

echo "DOD PASS"
