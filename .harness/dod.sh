#!/usr/bin/env bash
# Definition of Done: a `path` rule with expect "absent" can be declared with `against` instead of `record`.
# Fails on Base eaf438e, passes when done. Under 2 minutes.
set -euo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"

BASE=eaf438e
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

# 1. Scope guard (AC5): only the allowed files differ from Base (commits, index, working tree, untracked).
allowed='^(neurons/episodes\.py|neurons/CHANGELOG\.md|neurons/README\.md|docs/CONSTRAINT_CONTRACT\.md|tests/brain/test_constraint_form\.py|tests/server/test_admin_rules\.py|\.harness/.*)$'
changed=$( { git diff --name-only "$BASE"; git diff --name-only --cached "$BASE"; git ls-files --others --exclude-standard; } | sort -u)
outside=$(printf '%s\n' "$changed" | grep -Ev "$allowed" | grep -v '^$' || true)
[ -z "$outside" ] || fail "files outside the task's scope changed since $BASE: $(echo $outside)"
# Existing tests may only gain lines.
for f in $(git ls-tree -r --name-only "$BASE" -- tests); do
  [ -f "$f" ] || fail "existing test file $f was removed"
  removed=$(git diff --numstat "$BASE" -- "$f" | awk '{print $2}')
  [ -z "$removed" ] || [ "$removed" = 0 ] || fail "existing test file $f had $removed line(s) removed or changed"
done
# Inside episodes.py only _rule and the declare_constraint docstring may change.
"$python_bin" - "$BASE" <<'PY' || exit 1
import ast, subprocess, sys
base = subprocess.run(["git", "show", f"{sys.argv[1]}:neurons/episodes.py"], capture_output=True, text=True,
                      check=True).stdout
now = open("neurons/episodes.py", encoding="utf-8").read()
def defs(src):
    out = {}
    for node in ast.parse(src).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            if node.name == "declare_constraint":
                node.body = node.body[1:]  # the docstring may change
            out[node.name] = ast.dump(node)
        else:
            out.setdefault("<module>", []).append(ast.dump(node))
    return out
b, n = defs(base), defs(now)
moved = sorted(k for k in set(b) | set(n) if k != "_rule" and b.get(k) != n.get(k))
if moved:
    sys.exit(f"DOD FAIL: neurons/episodes.py changed outside _rule: {moved}")
PY

# 2. The new tests exist (AC1-AC4).
count() { "$python_bin" -c "
import importlib, sys, unittest
mod, cls = sys.argv[1].rsplit('.', 1)
case = getattr(importlib.import_module(mod), cls, None)
print(unittest.defaultTestLoader.loadTestsFromTestCase(case).countTestCases() if isinstance(case, type) else 0)" "$1" || echo 0; }
n=$(count brain.test_constraint_form.AbsentAgainstTest)
[ "$n" -ge 5 ] || fail "brain.test_constraint_form.AbsentAgainstTest has $n tests, needs at least 5"
n=$(count server.test_admin_rules.AbsentAgainstOverHttpTest)
[ "$n" -ge 3 ] || fail "server.test_admin_rules.AbsentAgainstOverHttpTest has $n tests, needs at least 3"

# 3. Tests: the constraint, episode, pack and admin-rule modules.
"$python_bin" -m unittest -q brain.test_constraint_form brain.test_episodes brain.test_pack brain.test_pack_examples \
  server.test_admin_rules || fail "unit tests fail"

# 4. Behavioural probes through the public API, independent of the task's tests.
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
"$python_bin" - "$work" <<'PY' || exit 1
import json, os, subprocess, sys
from neurons.graph import FACT, Graph
from neurons.episodes import EpisodeBrain, Vetoed, constraints, declare_constraint

def check(cond, what):
    if not cond:
        sys.exit(f"DOD FAIL: {what}")

RULE = {"shape": "path", "expect": "absent", "paths": [["guarded_as"]], "against": "guard:human-only",
        "owner": "usecase:repo", "on_fail": "refuse"}

def graph():
    g = Graph()
    g.add_node("guard:human-only", "guard", FACT)
    g.add_node("file:approved", "file", FACT)
    g.add_node("file:readme", "file", FACT)
    g.add_edge("file:approved", "guarded_as", "guard:human-only", FACT)
    return g

def declare(g, id="constraint:human-only", **rule):
    rule = dict(rule)
    return declare_constraint(g, id, paths=rule.pop("paths", None), record=rule.pop("record", None),
                              shape=rule.pop("shape", None), **rule)

# AC1: declared with `against` and no record, stored as given, listed as enforced.
g = graph()
try:
    nid = declare(g, **RULE)
except ValueError as exc:
    sys.exit(f"DOD FAIL: the against-only absent rule is refused: {exc}")
check(nid == "constraint:human-only", f"declare returned {nid!r}")
check(g.node(nid).props == {k: v for k, v in RULE.items()}, f"stored props {g.node(nid).props!r}")
check(constraints(g) == [dict(RULE, id=nid, enforced=True)], f"listing {constraints(g)!r}")
g2 = graph()
declare(g2, **dict(RULE, against=["guard:human-only"]))
check(constraints(g2)[0]["enforced"] is True, "an against list is not enforced")

# AC2: the veto holds in an episode with no records.
brain = EpisodeBrain(g)
ep = brain.open_episode("session")
s = brain.suggest(ep, "file", [{"item": "file:approved", "prior": 1.0}, {"item": "file:readme", "prior": 0.5}])
check(s["winner"]["item"] == "file:readme", f"winner {s['winner']!r}")
check([v["item"] for v in s["vetoed"]] == ["file:approved"], f"vetoed {s['vetoed']!r}")
check("constraint:human-only" in s["vetoed"][0]["reason"], f"reason {s['vetoed'][0]['reason']!r}")
try:
    brain.commit(ep, "file:approved")
    sys.exit("DOD FAIL: committing the guarded file was not vetoed")
except Vetoed:
    pass
brain.commit(brain.open_episode("session"), "file:readme")

# AC4: neither given, or a malformed against, is refused and writes nothing.
g = graph()
seq = g.seq
for bad in (None, "", [], [""], [3], 3, {"a": 1}):
    rule = {k: v for k, v in RULE.items() if k != "against"}
    if bad is not None:
        rule["against"] = bad
    try:
        declare(g, **rule)
        sys.exit(f"DOD FAIL: an absent rule with no record and against={bad!r} was accepted")
    except ValueError as exc:
        check("record" in str(exc) and "against" in str(exc), f"the refusal does not name record and against: {exc}")
for rule in ({"shape": "path_hits_record", "paths": [["guarded_as"]], "against": "guard:human-only"},
             {"paths": [["guarded_as"]], "against": "guard:human-only"}):
    try:
        declare(g, **rule)
        sys.exit(f"DOD FAIL: path_hits_record without record was accepted: {rule!r}")
    except ValueError:
        pass
check(g.seq == seq and constraints(g) == [], "a refused declaration wrote to the graph")

# AC5: Base's declarations store the same props.
g = graph()
declare(g, "legacy", paths=[["carries"]], record="sensitivity")
check(g.node("constraint:legacy").props == {"shape": "path_hits_record", "paths": [["carries"]], "record": "sensitivity"},
      "the legacy props changed")
check("enforced" not in constraints(g)[0], "the 0.2.0 listing form changed")
both = dict(RULE, record="sensitivity")
declare(g, "both", **both)
check(g.node("constraint:both").props == both, "a rule with both record and against changed")

# AC3 end to end: the admin route through `python -m neurons.pack check`.
def pack_check(rule, name):
    pack = {"schema": "neurons.pack/1", "id": "repo", "version": "1",
            "facts": [{"id": "guard:human-only", "type": "guard"}],
            "constraints": [dict(rule, id="constraint:human-only")]}
    path = os.path.join(sys.argv[1], name)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(pack, fh)
    return subprocess.run([sys.executable, "-m", "neurons.pack", "check", path], capture_output=True, text=True,
                          timeout=60)
r = pack_check(RULE, "ok.json")
check(r.returncode == 0 and '"ok": true' in r.stdout, f"pack check refuses the rule: {r.stdout}{r.stderr}")
r = pack_check({k: v for k, v in RULE.items() if k != "against"}, "neither.json")
check(r.returncode != 0, "pack check accepts an absent rule with neither record nor against")
PY

# 5. Docs (AC6): the lines added since Base say it.
added() { git diff "$BASE" -- "$1" | grep -E '^\+' | grep -Ev '^\+\+\+' || true; }
for f in docs/CONSTRAINT_CONTRACT.md neurons/README.md; do
  a=$(added "$f")
  printf '%s\n' "$a" | grep -q '`against`' || fail "$f gains no line naming \`against\` for an absent rule"
  printf '%s\n' "$a" | grep -q '`record`' || fail "$f gains no line naming \`record\` for an absent rule"
  printf '%s\n' "$a" | grep -qi 'neither' || fail "$f does not say a rule with neither is refused"
done
fixed=$(awk '/^## 0\.3\.0/{r=1} /^## 0\.2\.0/{r=0} r' neurons/CHANGELOG.md | awk '/^### Fixed/{f=1;next} /^### /{f=0} f')
printf '%s\n' "$fixed" | grep -q 'against' || fail "neurons/CHANGELOG.md 0.3.0 Fixed has no bullet for against"
printf '%s\n' "$fixed" | grep -q 'absent' || fail "neurons/CHANGELOG.md 0.3.0 Fixed bullet does not name expect absent"
for f in docs/CONSTRAINT_CONTRACT.md neurons/README.md neurons/CHANGELOG.md; do
  if added "$f" | grep -Eq 'TODO|TBD|<<FILL'; then fail "$f gains a TODO/TBD/<<FILL"; fi
done

echo "DOD PASS"
