#!/usr/bin/env bash
# Definition of Done: a record a path constraint reads can't mention a neuron of a type the constraint's paths never
# end at, and a refused open_episode writes nothing. Fails on Base 6c10d3c, passes when done. Under 2 minutes.
set -euo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"

BASE=6c10d3c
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

# 1. Scope guard (AC6): only the allowed files differ from Base (commits, index, working tree, untracked).
allowed='^(neurons/episodes\.py|neurons/CHANGELOG\.md|neurons/README\.md|tests/brain/test_record_reach\.py|tests/server/test_record_reach_api\.py|\.harness/.*|docs/validation/.*)$'
changed=$( { git diff --name-only "$BASE"; git diff --name-only --cached "$BASE"; git ls-files --others --exclude-standard; } | sort -u)
outside=$(printf '%s\n' "$changed" | grep -Ev "$allowed" | grep -v '^$' || true)
[ -z "$outside" ] || fail "files outside the task's scope changed since $BASE: $(echo $outside)"
# Existing tests may only gain lines.
for f in $(git ls-tree -r --name-only "$BASE" -- tests); do
  [ -f "$f" ] || fail "existing test file $f was removed"
  removed=$(git diff --numstat "$BASE" -- "$f" | awk '{print $2}')
  [ -z "$removed" ] || [ "$removed" = 0 ] || fail "existing test file $f had $removed line(s) removed or changed"
done
# Inside episodes.py only EpisodeBrain.record, EpisodeBrain.open_episode and new private helpers may change.
"$python_bin" - "$BASE" <<'PY' || exit 1
import ast, subprocess, sys
base = subprocess.run(["git", "show", f"{sys.argv[1]}:neurons/episodes.py"], capture_output=True, text=True,
                      check=True).stdout
now = open("neurons/episodes.py", encoding="utf-8").read()
FREE = {"EpisodeBrain.record", "EpisodeBrain.open_episode"}
def defs(src):
    out = {}
    for node in ast.parse(src).body:
        if isinstance(node, ast.ClassDef) and node.name == "EpisodeBrain":
            rest = []
            for item in node.body:
                if isinstance(item, ast.FunctionDef):
                    out[f"EpisodeBrain.{item.name}"] = ast.dump(item)
                else:
                    rest.append(ast.dump(item))
            out["EpisodeBrain.<body>"] = rest
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            out[node.name] = ast.dump(node)
        else:
            out.setdefault("<module>", []).append(ast.dump(node))
    return out
b, n = defs(base), defs(now)
moved = sorted(k for k in set(b) | set(n) if k not in FREE and b.get(k) != n.get(k)
               and not (k not in b and k.startswith("_")))
if moved:
    sys.exit(f"DOD FAIL: neurons/episodes.py changed outside record, open_episode and new private helpers: {moved}")
PY

# 2. The new tests exist (AC5).
count() { "$python_bin" -c "
import importlib, sys, unittest
try:
    mod = importlib.import_module(sys.argv[1])
except ImportError:
    print(0); sys.exit()
print(unittest.defaultTestLoader.loadTestsFromModule(mod).countTestCases())" "$1" || echo 0; }
n=$(count brain.test_record_reach)
[ "$n" -ge 8 ] || fail "brain.test_record_reach has $n tests, needs at least 8"
n=$(count server.test_record_reach_api)
[ "$n" -ge 3 ] || fail "server.test_record_reach_api has $n tests, needs at least 3"

# 3. Tests: the new modules and the episode, constraint, MCP and admin-rule modules.
"$python_bin" -m unittest -q brain.test_record_reach server.test_record_reach_api brain.test_episodes \
  brain.test_constraint_form server.test_mcp server.test_mcp_waiter server.test_admin_rules \
  || fail "unit tests fail"

# 4. Behavioural probes through the public API, independent of the task's tests.
"$python_bin" - <<'PY' || exit 1
import json, sys
from neurons.graph import FACT, Graph
from neurons.episodes import EpisodeBrain, Vetoed, declare_constraint
from neurons.mcp import LocalBackend, McpServer

def check(cond, what):
    if not cond:
        sys.exit(f"DOD FAIL: {what}")

def repo():
    g = Graph()
    for a in ("apps", "docs"):
        g.add_node(f"area:{a}", "area", FACT)
        g.add_node(f"scope:{a}", "scope", FACT)
        g.add_edge(f"area:{a}", "in_scope", f"scope:{a}", FACT)
    declare_constraint(g, "constraint:task-scope", paths=[["in_scope"]], record="must_not_change")
    return g

# AC1: the wrong type is refused, names what it must, and writes nothing.
g = repo(); b = EpisodeBrain(g); ep = b.open_episode("task")
seq = g.seq
try:
    b.record(ep, "must_not_change", mentions=["area:apps"])
    sys.exit("DOD FAIL: a must_not_change record mentioning area:apps (an area, not a scope) was accepted")
except ValueError as exc:
    msg = str(exc)
    for part in ("must_not_change", "area:apps", "'area'", "scope"):
        check(part in msg, f"the refusal does not name {part}: {msg}")
check(g.seq == seq and b.episode(ep)["records"] == [], "a refused record wrote to the graph")

# AC2: the right type vetoes; an expected type nothing reaches yet is accepted; two rules give a union.
b.record(ep, "must_not_change", mentions=["scope:apps"])
try:
    b.commit(ep, "area:apps")
    sys.exit("DOD FAIL: area:apps was not vetoed after scope:apps was recorded")
except Vetoed:
    pass
cafe = Graph()
for i, t in (("dish:latte", "dish"), ("ingredient:milk", "ingredient"), ("allergen:dairy", "allergen"),
             ("allergen:sesame", "allergen")):
    cafe.add_node(i, t, FACT)
cafe.add_edge("dish:latte", "contains", "ingredient:milk", FACT)
cafe.add_edge("ingredient:milk", "has_allergen", "allergen:dairy", FACT)
declare_constraint(cafe, "allergens", paths=[["contains", "has_allergen"], ["has_allergen"]], record="allergy")
cb = EpisodeBrain(cafe); cep = cb.open_episode("visit")
cb.record(cep, "allergy", mentions=["allergen:sesame"])           # nothing reaches it today: still valid
cb.record(cep, "allergy", mentions=["allergen:dairy"])
try:
    cb.commit(cep, "dish:latte")
    sys.exit("DOD FAIL: the latte was not vetoed for a dairy allergy")
except Vetoed:
    pass
try:
    cb.record(cep, "allergy", mentions=["dish:latte"])
    sys.exit("DOD FAIL: an allergy record mentioning a dish was accepted")
except ValueError:
    pass
cafe.add_node("diet:vegan", "diet", FACT)
cafe.add_edge("ingredient:milk", "excluded_by", "diet:vegan", FACT)
declare_constraint(cafe, "diets", paths=[["contains", "excluded_by"]], record="allergy")
cb.record(cb.open_episode("visit"), "allergy", mentions=["diet:vegan", "allergen:dairy"])

# AC3: no end synapse yet, an unread kind, and the existence check.
empty = Graph()
empty.add_node("area:x", "area", FACT)
declare_constraint(empty, "constraint:task-scope", paths=[["in_scope"]], record="must_not_change")
eb = EpisodeBrain(empty)
eb.record(eb.open_episode("task"), "must_not_change", mentions=["area:x"])
b.record(b.open_episode("task"), "note", mentions=["area:apps"])
try:
    b.record(b.open_episode("task"), "must_not_change", mentions=["scope:nope"])
    sys.exit("DOD FAIL: an unknown mention is accepted")
except ValueError:
    pass

# AC4: a refused open writes nothing and uses up no id.
g = repo(); b = EpisodeBrain(g)
seq = g.seq
try:
    b.open_episode("task", context={"task": "not-a-neuron"})
    sys.exit("DOD FAIL: open_episode accepted a context.task that is no FACT neuron")
except ValueError:
    pass
check(g.seq == seq, f"a refused open wrote {g.seq - seq} event(s)")
first = b.open_episode("task")
check(first == "task:0001", f"after a refused open the first id is {first!r}, not 'task:0001'")
g.add_node("task:review", "task", FACT)
check(b.episode(b.open_episode("task", context={"task": "task:review"})).get("props", {}).get("task") == "task:review",
      "a valid context.task no longer opens")

# AC1 over MCP: the engine's ValueError reaches the agent as bad_request.
g = repo()
mcp = McpServer(LocalBackend(g, name="repo"), enable_admin=False)
def call(name, args):
    r = mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                            "params": {"name": name, "arguments": args}})["result"]
    return r["isError"], r["structuredContent"]
err, ep = call("brain_open_episode", {"kind": "task"})
check(not err, f"MCP open failed: {ep}")
err, out = call("brain_record", {"episode": ep["id"], "kind": "must_not_change", "mentions": ["area:apps"]})
check(err and out.get("code") == "bad_request", f"MCP wrong-type record: {json.dumps(out)}")
PY

# 5. Docs (AC5): the lines added since Base say it.
added() { git diff "$BASE" -- "$1" | grep -E '^\+' | grep -Ev '^\+\+\+' || true; }
a=$(added neurons/README.md)
printf '%s\n' "$a" | grep -qi 'type' || fail "neurons/README.md gains no line about the mention type rule"
printf '%s\n' "$a" | grep -q 'open_episode\|refused open\|uses up no id\|writes nothing' \
  || fail "neurons/README.md gains no line saying a refused open writes nothing"
c=$(awk '/^## 0\.3\.0/{r=1} /^## 0\.2\.0/{r=0} r' neurons/CHANGELOG.md)
cadded=$(added neurons/CHANGELOG.md)
printf '%s\n' "$cadded" | grep -qi 'type' || fail "neurons/CHANGELOG.md gains no line about the mention type rule"
printf '%s\n' "$cadded" | grep -q 'open_episode' || fail "neurons/CHANGELOG.md gains no line about open_episode"
printf '%s\n' "$c" | grep -q 'open_episode' || fail "the open_episode entry is not under 0.3.0"
for f in neurons/README.md neurons/CHANGELOG.md; do
  if added "$f" | grep -Eq 'TODO|TBD|<<FILL'; then fail "$f gains a TODO/TBD/<<FILL"; fi
done

echo "DOD PASS"
