#!/usr/bin/env bash
# Definition of Done: design audit of the original proposal (document task).
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
BASE=8d228eeb2df3fb23912bf4a82b543fcb8338654a
DOC=docs/DESIGN_AUDIT.md
fail() { echo "DOD FAIL: $*"; exit 1; }

# 1. The audit exists, with the required sections.
[ -f "$DOC" ] || fail "$DOC does not exist"
for h in "## Summary" "## Method" "## Requirement-by-requirement" "## Changes needed" "## Intentional divergences"; do
  grep -qxF "$h" "$DOC" || fail "missing section: $h"
done

# 2. No placeholders; sensible length.
grep -nE 'TODO|TBD|<<FILL|XXX' "$DOC" && fail "placeholder text left in $DOC"
words=$(wc -w < "$DOC")
[ "$words" -ge 1500 ] && [ "$words" -le 6000 ] || fail "word count $words outside 1500-6000"

# 3-5. One row per requirement with one verdict, evidence that exists, and a change for every gap.
python3 -I - "$DOC" <<'EOF' || exit 1
import os, re, sys
doc = open(sys.argv[1], encoding="utf-8").read()
verdicts = ("IMPLEMENTED", "PARTIAL", "DIVERGES", "MISSING", "DEFERRED")
changes = doc.split("\n## Changes needed", 1)[1].split("\n## ", 1)[0]
problems = []
for n in range(1, 34):
    rid = f"R{n:02d}"
    rows = [l for l in doc.splitlines() if re.match(rf"^\|\s*{rid}\s*\|", l)]
    if len(rows) != 1:
        problems.append(f"{rid}: expected exactly 1 table row, found {len(rows)}")
        continue
    found = [v for v in verdicts if re.search(rf"\b{v}\b", rows[0])]
    if len(found) != 1:
        problems.append(f"{rid}: expected exactly one verdict, found {found or 'none'}")
        continue
    verdict = found[0]
    cites = re.findall(r"([\w./-]+\.(?:py|md|txt|json|sh)):(\d+)", rows[0])
    if verdict in ("IMPLEMENTED", "PARTIAL", "DIVERGES") and not cites:
        problems.append(f"{rid}: {verdict} without a path:line citation")
    for path, line in cites:
        if not os.path.isfile(path):
            problems.append(f"{rid}: cited file {path} does not exist")
        elif int(line) < 1 or int(line) > sum(1 for _ in open(path, encoding="utf-8")):
            problems.append(f"{rid}: {path}:{line} is past the end of the file")
    if verdict in ("PARTIAL", "DIVERGES", "MISSING"):
        entry = re.search(rf"\b{rid}\b(.{{0,1500}})", changes, re.S)
        if not entry:
            problems.append(f"{rid}: {verdict} but no entry under 'Changes needed'")
        elif not (re.search(r"[Ee]ffort", entry.group(0)) and re.search(r"[Rr]isk", entry.group(0))):
            problems.append(f"{rid}: change entry lacks an effort or risk estimate")
if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems))
    sys.exit(1)
EOF

# 6. The audit is linked.
grep -q "DESIGN_AUDIT.md" README.md || fail "README.md does not link the audit"
grep -q "DESIGN_AUDIT.md" docs/DESIGN_VALIDATION.md || fail "docs/DESIGN_VALIDATION.md does not link the audit"

# 7. No code or test changed, and the suite is green.
changed=$( { git diff --name-only "$BASE" -- waiter_brain tests simulate.py demo.py requirements.txt .claude;
             git ls-files --others --exclude-standard -- waiter_brain tests simulate.py demo.py .claude; } | sort -u)
[ -z "$changed" ] || fail "code changed (out of scope): $changed"
out=$(python3 -m unittest discover -s tests -t tests 2>&1 | tail -3)
echo "$out" | grep -q "^OK" || fail "tests are not green: $out"
echo "$out" | grep -q "Ran 113 tests" || fail "expected 113 tests: $out"

echo "DOD PASS"
