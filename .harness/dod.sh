#!/usr/bin/env bash
# Definition of Done: pilot replay. Fails on Base d2fb49d, passes when done. Target under 2 minutes.
set -euo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"

BASE=d2fb49d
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

# 1. Scope guard (AC6): the core, clients, infra, the trial and existing tests are unchanged, committed and in the
#    working tree. apps/ holds unrelated pre-existing staged work, so only its committed history is checked.
guarded=(neurons ':!neurons/CHANGELOG.md' clients infra examples/baas_trial tests ':!tests/brain/test_pilot_replay.py')
git diff --quiet "$BASE" HEAD -- "${guarded[@]}" || fail "guarded paths changed in commits since $BASE"
git diff --quiet -- "${guarded[@]}" || fail "guarded paths changed in the working tree"
git diff --cached --quiet -- "${guarded[@]}" || fail "guarded paths changed in the index"
git diff --quiet "$BASE" HEAD -- apps || fail "apps/ changed in commits since $BASE"
[ -z "$(git ls-files --others --exclude-standard -- neurons clients infra examples/baas_trial)" ] \
  || fail "untracked files added under guarded paths"

# 2. The package exists, and nothing in it reaches the network.
for f in examples/pilot/__init__.py examples/pilot/inputs.py examples/pilot/replay.py examples/pilot/report.py \
         examples/pilot/fixtures.py examples/pilot/README.md tests/brain/test_pilot_replay.py; do
  [ -f "$f" ] || fail "$f is missing"
done
if grep -nE '^[[:space:]]*(import|from)[[:space:]]+(urllib|http|socket|ssl|requests|httpx|aiohttp|asyncio|anthropic|openai)\b' \
     examples/pilot/*.py; then
  fail "examples/pilot imports a network module"
fi

# 3. Tests: the new module (at least 15 tests) and the trust core it relies on.
count=$("$python_bin" -c "import sys,unittest; sys.path[:0]=['.','tests']; print(unittest.defaultTestLoader.loadTestsFromName('brain.test_pilot_replay').countTestCases())") \
  || fail "tests/brain/test_pilot_replay.py does not load"
[ "$count" -ge 15 ] || fail "test_pilot_replay has $count tests, needs at least 15"
(cd tests && "../$python_bin" -m unittest -q brain.test_pilot_replay brain.test_trust brain.test_trust_boundaries) \
  || fail "unit tests fail"

# 4. Behavioural probes through the CLI, independent of the task's tests (AC1 to AC4).
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
"$python_bin" -m examples.pilot.fixtures "$work/fx" >/dev/null || fail "fixture generator failed"
for name in clean wrong-source tiny no-economics; do
  [ -f "$work/fx/$name/catalogue.json" ] && [ -f "$work/fx/$name/transcripts.jsonl" ] || fail "fixture $name missing"
done
records=$(wc -l < "$work/fx/clean/transcripts.jsonl")
[ "$records" -le 2000 ] || fail "clean fixture has $records records, at most 2000"

run() {  # run <fixture> <outdir>
  "$python_bin" -m examples.pilot.replay check --catalogue "$work/fx/$1/catalogue.json" \
    --transcripts "$work/fx/$1/transcripts.jsonl" >/dev/null || fail "check failed on fixture $1"
  "$python_bin" -m examples.pilot.replay replay --catalogue "$work/fx/$1/catalogue.json" \
    --transcripts "$work/fx/$1/transcripts.jsonl" --out "$2" >/dev/null || fail "replay failed on fixture $1"
  [ -f "$2/report.json" ] && [ -f "$2/report.md" ] || fail "replay of $1 wrote no report.json and report.md"
}
verdict() { "$python_bin" -c "import json,sys; print(json.load(open(sys.argv[1], encoding='utf-8'))['verdict']['result'])" "$1/report.json"; }

run clean "$work/clean-1"
run clean "$work/clean-2"
cmp -s "$work/clean-1/report.json" "$work/clean-2/report.json" || fail "replay is not deterministic (report.json differs)"
[ "$(verdict "$work/clean-1")" = PASS ] || fail "clean fixture verdict is $(verdict "$work/clean-1"), expected PASS"
run wrong-source "$work/wrong"
[ "$(verdict "$work/wrong")" = FAIL ] || fail "wrong-source fixture verdict is $(verdict "$work/wrong"), expected FAIL"
for name in tiny no-economics; do
  run "$name" "$work/$name"
  [ "$(verdict "$work/$name")" = INCONCLUSIVE ] || fail "$name fixture verdict is $(verdict "$work/$name"), expected INCONCLUSIVE"
done

# The report carries no transcript content: no subject, record id or question text from the fixture.
"$python_bin" - "$work/fx/clean/transcripts.jsonl" "$work/clean-1" <<'PY' || exit 1
import json, sys
rows = [json.loads(line) for line in open(sys.argv[1], encoding="utf-8") if line.strip()]
needles = {r["subject"] for r in rows} | {r["id"] for r in rows} | {r["question"] for r in rows}
needles = {n for n in needles if isinstance(n, str) and len(n) >= 6}
for name in ("report.json", "report.md"):
    text = open(f"{sys.argv[2]}/{name}", encoding="utf-8").read()
    leaked = sorted(n for n in needles if n in text)
    if leaked:
        sys.exit(f"DOD FAIL: {name} contains transcript content ({len(leaked)} items)")
report = json.load(open(f"{sys.argv[2]}/report.json", encoding="utf-8"))
for field in ("trusted_hit_rate", "would_serve", "promotions", "avoided", "k2", "verdict"):
    if field not in report:
        sys.exit(f"DOD FAIL: report.json lacks '{field}'")
PY

# check: content-free errors, personal-data rejection, non-zero exit, no files written.
cat > "$work/bad.jsonl" <<'JSONL'
{"id": "r-1", "at": 1700000000, "subject": "s-1", "question": "q", "model_answer": 1}
{"id": "r-2", "at": "not-a-time", "subject": "s-2", "question": "SECRET-LINE-CONTENT-7731", "model_answer": 1}
{"id": "r-3", "at": 1700000100, "subject": "alice.pilot@example.com", "question": "q", "model_answer": 1}
this is not json SECRET-LINE-CONTENT-7731
JSONL
before=$(ls -A "$work" | wc -l)
if out=$("$python_bin" -m examples.pilot.replay check --catalogue "$work/fx/clean/catalogue.json" --transcripts "$work/bad.jsonl" 2>&1); then
  fail "check exits 0 on malformed transcripts"
fi
printf '%s' "$out" | grep -q 'SECRET-LINE-CONTENT-7731' && fail "check echoes line content"
printf '%s' "$out" | grep -q 'alice.pilot@example.com' && fail "check echoes a personal-data subject"
printf '%s' "$out" | grep -qE '\b2\b' || fail "check does not name the malformed line number"
printf '%s' "$out" | grep -qE '\b4\b' || fail "check does not name the non-JSON line number"
[ "$(ls -A "$work" | wc -l)" = "$before" ] || fail "check wrote files"

# 5. Docs (AC5).
readme=examples/pilot/README.md
for heading in "Data export" "Run" "Reading the verdict" "What this does not prove"; do
  grep -qE "^#+ +$heading\$" "$readme" || fail "$readme lacks the section '$heading'"
done
if grep -nE 'TODO|TBD|<<FILL' "$readme"; then fail "$readme has placeholders"; fi
grep -q 'examples/pilot' docs/BRAIN_AS_A_SERVICE.md || fail "the design's implementation status does not mention examples/pilot"
grep -qi 'pilot replay' neurons/CHANGELOG.md || fail "neurons/CHANGELOG.md has no pilot replay line"

echo "DOD PASS"
