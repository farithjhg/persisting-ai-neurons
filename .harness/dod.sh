#!/usr/bin/env bash
# Definition of Done: a Neurons brain for this repository's own development. Fails on Base 9905a64, passes when done.
# Under 2 minutes.
set -euo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"

BASE=9905a64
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
guarded=(neurons clients infra deploy apps
         ':(exclude)examples/repo_brain' examples
         .claude/harness/gate.sh .claude/harness/approve.sh .claude/harness/resume.sh
         .claude/settings.json .claude/CLAUDE.md)
git diff --quiet "$BASE" HEAD -- "${guarded[@]}" || fail "guarded paths changed in commits since $BASE"
git diff --quiet -- "${guarded[@]}" || fail "guarded paths changed in the working tree"
git diff --cached --quiet -- "${guarded[@]}" || fail "guarded paths changed in the index"
[ -z "$(git ls-files --others --exclude-standard -- "${guarded[@]}")" ] || fail "untracked files under guarded paths"
# Existing tests and PROTOCOL.md may only gain lines, never lose or change one.
for f in $(git ls-tree -r --name-only "$BASE" -- tests) .claude/harness/PROTOCOL.md; do
  [ -f "$f" ] || fail "existing file $f was removed"
  removed=$(git diff --numstat "$BASE" -- "$f" | awk '{print $2}')
  [ -z "$removed" ] || [ "$removed" = 0 ] || fail "existing file $f had $removed line(s) removed or changed"
done

# 2. Files exist.
for f in examples/repo_brain/__init__.py examples/repo_brain/pack.json examples/repo_brain/seed.py \
         examples/repo_brain/mcp.py examples/repo_brain/README.md tests/server/test_repo_brain.py; do
  [ -f "$f" ] || fail "$f is missing"
done

# 3. AC1: the pack passes the pack validator.
"$python_bin" -m neurons.pack check examples/repo_brain/pack.json >/dev/null || fail "neurons.pack check rejects the pack"

# 4. Tests: the new module (at least 12 tests) and the existing MCP tests.
count=$("$python_bin" -c "import unittest; print(unittest.defaultTestLoader.loadTestsFromName('server.test_repo_brain').countTestCases())") \
  || fail "tests/server/test_repo_brain.py does not load"
[ "$count" -ge 12 ] || fail "server.test_repo_brain has $count tests, needs at least 12"
"$python_bin" -m unittest -q server.test_repo_brain server.test_mcp_waiter server.test_mcp || fail "unit tests fail"

# 5. Behavioural probes through the real entry point, independent of the task's tests (AC1 to AC5).
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
"$python_bin" - "$work" <<'PY' || exit 1
import json, os, subprocess, sys
from pathlib import Path

work = Path(sys.argv[1])
root = Path.cwd()

def fail(msg):
    print(f"DOD FAIL: {msg}", file=sys.stderr)
    sys.exit(1)

# AC1: the pack's declarations.
pack = json.loads((root / "examples/repo_brain/pack.json").read_text(encoding="utf-8"))
if pack.get("schema") != "neurons.pack/1":
    fail("pack schema is not neurons.pack/1")
facts = {f["id"]: f for f in pack.get("facts", [])}
areas = ["neurons", "clients", "infra", "deploy", "apps", "examples", "tests", "docs", "harness-spec", "harness-gate"]
runtime = {".harness/active", ".harness/.approved"}
for a in areas:
    f = facts.get(f"area:{a}")
    if f is None or f.get("type") != "area":
        fail(f"pack lacks FACT area:{a}")
    paths = (f.get("props") or {}).get("paths")
    if not paths:
        fail(f"area:{a} has no paths")
    for p in paths:
        if p not in runtime and not (root / p).exists():
            fail(f"area:{a} names a path that does not exist: {p}")
    if f"scope:{a}" not in facts:
        fail(f"pack lacks scope:{a}")
for need in ("guard:human-only", "check:brain-tests", "check:all-tests", "check:dod"):
    if need not in facts:
        fail(f"pack lacks {need}")
for c in ("check:brain-tests", "check:all-tests", "check:dod"):
    if not (facts[c].get("props") or {}).get("command"):
        fail(f"{c} has no command")
syn = {(s["src"], s["rel"], s["dst"]) for s in pack.get("synapses", [])}
for a in areas:
    if (f"area:{a}", "in_scope", f"scope:{a}") not in syn:
        fail(f"pack lacks area:{a} -in_scope-> scope:{a}")
if ("area:harness-gate", "guarded_as", "guard:human-only") not in syn:
    fail("pack lacks area:harness-gate -guarded_as-> guard:human-only")
if not any(r == "verified_by" and s == "area:neurons" for s, r, _ in syn):
    fail("pack lacks a FACT area:neurons -verified_by-> check synapse")
cons = {c["id"]: c for c in pack.get("constraints", [])}
ts, ho = cons.get("constraint:task-scope"), cons.get("constraint:human-only")
if not ts or ts.get("shape") != "path_hits_record" or ts.get("record") != "must_not_change" \
        or ts.get("paths") != [["in_scope"]] or ts.get("on_fail") != "refuse":
    fail(f"constraint:task-scope is not as GOAL fixes it: {ts}")
if not ho or ho.get("shape") != "path" or ho.get("expect") != "absent" or ho.get("paths") != [["guarded_as"]] \
        or ho.get("against") != "guard:human-only" or ho.get("on_fail") != "refuse":
    fail(f"constraint:human-only is not as GOAL fixes it: {ho}")
sigs = {s["id"]: s for s in pack.get("signals", [])}
for sid, on, delta in (("signal:check-caught", "accepted", 0.5), ("signal:check-missed", "rejected", -0.3)):
    s = sigs.get(sid)
    if not s or s.get("on") != on or s.get("relation") != "verified_by" or abs(s.get("delta", 0) - delta) > 1e-9:
        fail(f"{sid} is not as GOAL fixes it: {s}")

# An MCP session over stdio against the real entry point.
brain = work / "brain"
env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(root), os.environ.get("PYTHONPATH")])))

class Session:
    def __init__(self):
        self.p = subprocess.Popen([sys.executable, "-m", "examples.repo_brain.mcp", "--brain", str(brain)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  text=True, cwd=root, env=env)
        self.n = 0
        self.rpc("initialize", {})

    def rpc(self, method, params):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        line = self.p.stdout.readline()
        if not line:
            fail(f"the MCP server exited: {self.p.stderr.read()[-2000:]}")
        reply = json.loads(line)
        if "result" not in reply:
            fail(f"{method} failed: {reply}")
        return reply["result"]

    def call(self, name, args, error=None):
        r = self.rpc("tools/call", {"name": name, "arguments": args})
        out = r["structuredContent"]
        if error is None and r["isError"]:
            fail(f"{name} {args} failed: {out}")
        if error is not None and (not r["isError"] or out.get("code") != error):
            fail(f"{name} {args} should fail with {error}, got {out}")
        return out

    def close(self):
        self.p.stdin.close()
        if self.p.wait(timeout=60) != 0:
            fail(f"the MCP server exited with {self.p.returncode}: {self.p.stderr.read()[-2000:]}")
        self.p.stdout.close()
        self.p.stderr.close()

def events():
    f = brain / "events.jsonl"
    return f.read_text(encoding="utf-8").count("\n") if f.exists() else 0

# AC2: seeded on open, rules listed, no admin tools; a second open writes nothing.
s = Session()
names = {t["name"] for t in s.rpc("tools/list", {})["tools"]}
if "brain_commit" not in names or any(n in names for n in ("brain_declare_fact", "brain_declare_constraint")):
    fail(f"tool list is wrong without --enable-admin: {sorted(names)}")
status = s.call("brain_status", {})
listed = {c["id"]: c for c in status["constraints"]}
for cid in ("constraint:task-scope", "constraint:human-only"):
    if not listed.get(cid, {}).get("enforced"):
        fail(f"{cid} is not listed as enforced: {status['constraints']}")
if {"signal:check-caught", "signal:check-missed"} - {x["id"] for x in status["signals"]}:
    fail(f"signals missing from brain_status: {status['signals']}")
s.close()
seeded = events()
if seeded == 0:
    fail("opening an empty directory seeded nothing")
Session().close()
if events() != seeded:
    fail(f"a second open appended {events() - seeded} event(s)")

# AC3: enforcement.
s = Session()
ep = s.call("brain_open_episode", {"kind": "harness_task"})["id"]
s.call("brain_commit", {"episode": ep, "item": "area:harness-gate"}, error="vetoed")
s.call("brain_record", {"episode": ep, "kind": "must_not_change", "mentions": ["scope:nope"]}, error="bad_request")
s.call("brain_record", {"episode": ep, "kind": "must_not_change", "mentions": ["scope:neurons"]})
s.call("brain_commit", {"episode": ep, "item": "area:neurons"}, error="vetoed")
sug = s.call("brain_suggest", {"episode": ep, "need": "areas",
                               "candidates": [{"item": "area:neurons", "prior": 1.0}, {"item": "area:docs", "prior": 0.5}]})
if "area:neurons" not in [v["item"] for v in sug["vetoed"]]:
    fail(f"brain_suggest did not veto area:neurons: {sug}")
s.call("brain_commit", {"episode": ep, "item": "area:docs"})
s.call("brain_close_episode", {"episode": ep, "outcome": "complete"})

# AC4: learning from a settled check suggestion.
ep2 = s.call("brain_open_episode", {"kind": "harness_task"})["id"]
sug = s.call("brain_suggest", {"episode": ep2, "need": "checks", "for": "area:neurons",
                               "candidates": [{"item": "check:brain-tests", "prior": 0.4}]})
if not sug.get("suggestion") or sug["winner"]["item"] != "check:brain-tests":
    fail(f"brain_suggest for checks did not suggest check:brain-tests: {sug}")
s.call("brain_settle", {"episode": ep2, "suggestion": sug["suggestion"], "outcome": "accepted"})
closed = s.call("brain_close_episode", {"episode": ep2, "outcome": "complete"})
if not any(x["src"] == "area:neurons" and x["relation"] == "verified_by" and x["dst"] == "check:brain-tests"
           for x in closed["learned"]):
    fail(f"closing did not learn area:neurons -verified_by-> check:brain-tests: {closed}")
s.close()

# Across a restart: the lesson ranks the check first; closing again changes nothing.
s = Session()
again = s.call("brain_close_episode", {"episode": ep2, "outcome": "complete"})
if not again.get("replayed"):
    fail(f"closing the episode again was not a replay: {again}")
ep3 = s.call("brain_open_episode", {"kind": "harness_task"})["id"]
sug = s.call("brain_suggest", {"episode": ep3, "need": "checks", "for": "area:neurons",
                               "candidates": [{"item": "check:all-tests", "prior": 0.5},
                                              {"item": "check:brain-tests", "prior": 0.4}]})
if sug["ranked"][0]["item"] != "check:brain-tests":
    fail(f"after a restart the learned check is not ranked first: {sug['ranked']}")
s.close()

from neurons import open_brain
from neurons.graph import LEARNED
g = open_brain(str(brain))
try:
    if g.edge("area:neurons", "verified_by", "check:brain-tests", LEARNED) is None:
        fail("no LEARNED area:neurons -verified_by-> check:brain-tests synapse on disk")
    ev = g.evidence("area:neurons", "verified_by", "check:brain-tests")
    if not ev or ev.get("+") != 1:
        fail(f"the learned synapse should have one positive episode, has {ev}")
finally:
    with g.lock:
        g.flush_activity()
        if g.log is not None:
            g.log.close()

# AC5: wiring.
servers = json.loads((root / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
rb = servers.get("repo-brain")
if not rb or rb.get("args", [])[:2] != ["-m", "examples.repo_brain.mcp"] \
        or "./.neurons/repo-brain" not in rb.get("args", []) or "--enable-admin" in rb.get("args", []):
    fail(f".mcp.json repo-brain entry is wrong: {rb}")
base = json.loads(subprocess.run(["git", "show", "9905a64:.mcp.json"], capture_output=True, text=True,
                                 check=True).stdout)["mcpServers"]
for name in ("neurons", "neurons-consult"):
    if servers.get(name) != base[name]:
        fail(f".mcp.json entry {name} changed")
if ".neurons/**/brain.lock" not in (root / ".gitignore").read_text(encoding="utf-8").splitlines():
    fail(".gitignore does not ignore .neurons/**/brain.lock")
protocol = (root / ".claude/harness/PROTOCOL.md").read_text(encoding="utf-8")
section = protocol.split("\n## Brain", 1)
if len(section) != 2:
    fail("PROTOCOL.md has no '## Brain' section")
for word in ("repo-brain", "harness_task", "must_not_change", "brain_commit", "brain_settle", "brain_close_episode"):
    if word not in section[1]:
        fail(f"PROTOCOL.md's Brain section does not mention {word!r}")
for doc in ("README.md", "docs/FUNCTIONAL-DOCUMENTATION.md"):
    if "examples/repo_brain" not in (root / doc).read_text(encoding="utf-8"):
        fail(f"{doc} does not mention examples/repo_brain")
readme = (root / "examples/repo_brain/README.md").read_text(encoding="utf-8")
for word in ("must_not_change", "constraint:human-only", "PreToolUse"):
    if word not in readme:
        fail(f"examples/repo_brain/README.md does not mention {word!r}")
print("DOD PASS")
PY
