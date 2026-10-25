#!/usr/bin/env bash
# Definition of Done: storage integrity (torn log tail, single-writer lock). Fails on Base 9f16f6c, passes when done.
set -euo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"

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

# 1. Behavioural probes in disposable directories, independent of the tests the task adds.
"$python_bin" - <<'PY' || exit 1
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.getcwd()
sys.path.insert(0, ROOT)
import neurons
from neurons import store
from neurons.graph import FACT

problems = []
Locked = getattr(store, "BrainLockedError", None)
Corrupt = getattr(store, "CorruptLogError", None)


def new_dir(tag):
    return tempfile.mkdtemp(prefix=f"dod-storage-{tag}-")


def close(g):
    if g is not None and g.log is not None:
        g.log.close()


def files(d):
    out = {}
    for name in sorted(os.listdir(d)):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            with open(p, "rb") as f:
                out[name] = f.read()
    return out


# API surface.
for name, cls in (("BrainLockedError", Locked), ("CorruptLogError", Corrupt)):
    if cls is None or name not in neurons.__all__ or getattr(neurons, name, None) is not cls:
        problems.append(f"{name} is absent from neurons.store or not exported from neurons")
if Corrupt is not None and not issubclass(Corrupt, json.JSONDecodeError):
    problems.append("CorruptLogError must subclass json.JSONDecodeError (existing tests assert JSONDecodeError)")
if Locked is not None and not issubclass(Locked, RuntimeError):
    problems.append("BrainLockedError must subclass RuntimeError")
if store.SNAPSHOT_FORMAT != 1:
    problems.append("SNAPSHOT_FORMAT changed: the on-disk format must stay 1")

# Defect 1: torn final line (the exact reproduction from GOAL).
d = new_dir("torn")
g = None
try:
    g = store.open_brain(d)
    g.add_node("n:1", "note", FACT)
    close(g)
    with open(os.path.join(d, "events.jsonl"), "a", encoding="utf-8") as f:
        f.write('{"seq":')
    g = store.open_brain(d)
    g.add_node("n:2", "note", FACT)
    close(g)
    g = store.open_brain(d)
    if "n:2" not in g.nodes:
        problems.append("torn tail: acknowledged write n:2 was lost on reopen")
    g.add_node("n:3", "note", FACT)
    g.add_node("n:4", "note", FACT)
    close(g)
    g = store.open_brain(d)
    missing = {"n:1", "n:2", "n:3", "n:4"} - set(g.nodes)
    if missing:
        problems.append(f"torn tail: acknowledged writes lost after more writes: {sorted(missing)}")
    close(g)
    with open(os.path.join(d, "events.jsonl"), "rb") as f:
        raw = f.read()
    if raw and not raw.endswith(b"\n"):
        problems.append("torn tail: events.jsonl does not end with a committed line after repair")
    for number, line in enumerate(raw.splitlines(), 1):
        try:
            json.loads(line)
        except ValueError:
            problems.append(f"torn tail: events.jsonl line {number} still does not parse after repair")
            break
    kept = [n for n in os.listdir(d) if n.startswith("events.jsonl.torn.")]
    if not any(b'{"seq":' in open(os.path.join(d, n), "rb").read() for n in kept):
        problems.append("torn tail: the torn bytes were not kept in an events.jsonl.torn.<n> file")
except Exception as error:
    problems.append(f"torn tail: brain unopenable or write failed: {type(error).__name__}: {error}")
finally:
    close(g)
    shutil.rmtree(d, ignore_errors=True)

# Mid-file corruption stays refused, with a named error, and nothing is rewritten.
d = new_dir("mid")
g = None
try:
    g = store.open_brain(d)
    for i in range(6):
        g.add_node(f"m:{i}", "note", FACT)
    close(g)
    path = os.path.join(d, "events.jsonl")
    with open(path, "rb") as f:
        lines = f.read().splitlines(keepends=True)
    lines.insert(3, b"not json\n")
    with open(path, "wb") as f:
        f.writelines(lines)
    before = {k: v for k, v in files(d).items() if k.startswith(("events.jsonl", "snapshot.json"))}
    try:
        g = store.open_brain(d)
        problems.append("mid-file corruption: the brain opened")
    except Exception as error:
        if Corrupt is None or not isinstance(error, Corrupt):
            problems.append(f"mid-file corruption raised {type(error).__name__}, not CorruptLogError")
        elif "events.jsonl" not in str(error) or "line 4" not in str(error):
            problems.append(f"CorruptLogError does not name the log and line 4: {error}")
    close(g)
    g = None
    after = {k: v for k, v in files(d).items() if k.startswith(("events.jsonl", "snapshot.json"))}
    if after != before:
        problems.append("mid-file corruption: the brain directory was rewritten or a forensic file was created")
finally:
    close(g)
    shutil.rmtree(d, ignore_errors=True)

# Defect 2: single writer, across processes and within one, and a killed holder leaves no stale lock.
HOLDER = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
from neurons import open_brain, FACT
g = open_brain(sys.argv[2], durable=True)
g.add_node("holder:1", "note", FACT)
print("held", flush=True)
time.sleep(120)
"""
d = new_dir("lock")
holder = None
g = None
try:
    holder = subprocess.Popen([sys.executable, "-c", HOLDER, ROOT, d], stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True)
    if holder.stdout.readline().strip() != "held":
        holder.kill()
        problems.append(f"lock: holder process failed: {holder.communicate(timeout=10)[1][-500:]}")
    else:
        try:
            g = store.open_brain(d)
            problems.append("lock: a second process opened a brain another process holds")
            close(g)
            g = None
        except Exception as error:
            if Locked is None or not isinstance(error, Locked):
                problems.append(f"lock: second process got {type(error).__name__}, not BrainLockedError")
            elif os.path.basename(d) not in str(error):
                problems.append(f"lock: BrainLockedError does not name the directory: {error}")
        for name in os.listdir(d):  # as tests/test_privacy.py does: every file stays readable while held
            path = os.path.join(d, name)
            if os.path.isfile(path):
                try:
                    with open(path, encoding="utf-8") as f:
                        f.read()
                except (OSError, ValueError) as error:
                    problems.append(f"lock: {name} is not readable as text while the brain is held: {error}")
        env =dict(os.environ, PYTHONPATH=ROOT, NEURONS_BRAIN_TOKEN="dod-brain-token-1", NEURONS_ADMIN_TOKEN="dod-admin-token-2")
        try:
            cli = subprocess.run([sys.executable, "-m", "neurons.server", "--brain", d, "--port", "0"], cwd=ROOT,
                                 env=env, capture_output=True, text=True, timeout=20)
            if cli.returncode == 0 or "Traceback" in cli.stderr or os.path.basename(d) not in cli.stderr:
                problems.append(f"lock: server CLI on a held brain must exit non-zero with one line naming it, "
                                f"got {cli.returncode}: {cli.stderr.strip()[-300:]}")
        except subprocess.TimeoutExpired:
            problems.append("lock: server CLI started serving a brain another process holds")
        holder.kill()
        holder.wait(10)
        try:
            g = store.open_brain(d)
            if "holder:1" not in g.nodes:
                problems.append("lock: the killed holder's acknowledged write is missing")
            try:
                second = store.open_brain(d)
                problems.append("lock: a second open in the same process was allowed")
                close(second)
            except Exception as error:
                if Locked is None or not isinstance(error, Locked):
                    problems.append(f"lock: same-process second open got {type(error).__name__}, not BrainLockedError")
            close(g)
            g = store.open_brain(d)  # released on close
        except Exception as error:
            problems.append(f"lock: brain not openable after the holder was killed or closed: "
                            f"{type(error).__name__}: {error}")
finally:
    if holder is not None and holder.poll() is None:
        holder.kill()
        holder.wait(10)
    if holder is not None:
        holder.stdout.close()
        holder.stderr.close()
    close(g)
    shutil.rmtree(d, ignore_errors=True)

# A refused open releases the lock.
d = new_dir("refused")
g = None
try:
    g = store.open_brain(d)
    g.add_node("r:1", "note", FACT)
    store.compact(g, d)
    close(g)
    snap = os.path.join(d, "snapshot.json")
    with open(snap, encoding="utf-8") as f:
        good = f.read()
    with open(snap, "w", encoding="utf-8") as f:
        f.write(good.replace('"format": 1', '"format": 2'))
    try:
        store.open_brain(d)
        problems.append("refused open: an unknown snapshot format was accepted")
    except ValueError:
        pass
    with open(snap, "w", encoding="utf-8") as f:
        f.write(good)
    try:
        g = store.open_brain(d)
    except Exception as error:
        problems.append(f"refused open left the directory locked: {type(error).__name__}: {error}")
finally:
    close(g)
    shutil.rmtree(d, ignore_errors=True)

# Old brain directories: format-1 files exactly as Base's store writes them (captured with the e2d2908 store, identical
# at 9f16f6c): snapshot without a format key, CRLF lines as on Windows, LF lines as on POSIX. They open, are not
# rewritten, and new events keep Base's keys.
SNAPSHOT = (b'{"activity": {}, "edges": [{"count": 1, "dst": "material:oak", "evidence": null, "grandfathered": null, '
            b'"layer": "fact", "peak": 0.0, "props": {}, "recent": null, "rel": "works_on", "src": "tool:saw", '
            b'"updated_at": 1760000000.0, "weight": 1.0}], "nodes": [{"created_at": 1760000000.0, "id": "material:oak", '
            b'"layer": "fact", "props": {}, "type": "material"}, {"created_at": 1760000000.0, "id": "tool:saw", '
            b'"layer": "fact", "props": {"name": "Saw"}, "type": "tool"}], "seq": 3}')
EVENTS = [b'{"id": "job:1", "layer": "episodic", "op": "node", "props": {"status": "open"}, "seq": 4, '
          b'"ts": 1760000000.0, "type": "job"}',
          b'{"id": "tool:saw", "op": "props", "props": {"name": "Big saw"}, "seq": 5, "ts": 1760000000.0}']
NODE_KEYS = {"id", "layer", "op", "props", "seq", "ts", "type"}
for ending in (b"\r\n", b"\n"):
    d = new_dir("v1")
    g = None
    try:
        with open(os.path.join(d, "snapshot.json"), "wb") as f:
            f.write(SNAPSHOT)
        with open(os.path.join(d, "events.jsonl"), "wb") as f:
            f.write(b"".join(line + ending for line in EVENTS))
        before = files(d)
        g = store.open_brain(d)
        if (sorted(g.nodes), g.seq, g.node("tool:saw").props) != (["job:1", "material:oak", "tool:saw"], 5,
                                                                    {"name": "Big saw"}):
            problems.append(f"format 1 ({ending!r} lines): opened to the wrong state")
        close(g)
        g = None
        after = {k: v for k, v in files(d).items() if k in before}
        if after != before:
            problems.append(f"format 1 ({ending!r} lines): open and close rewrote snapshot.json or events.jsonl")
        g = store.open_brain(d)
        g.add_node("new:1", "note", FACT)
        close(g)
        g = None
        with open(os.path.join(d, "events.jsonl"), "rb") as f:
            last = json.loads(f.read().splitlines()[-1])
        if set(last) != NODE_KEYS:
            problems.append(f"format: a node event now has keys {sorted(last)}, Base wrote {sorted(NODE_KEYS)}")
    except Exception as error:
        problems.append(f"format 1 ({ending!r} lines) did not open: {type(error).__name__}: {error}")
    finally:
        close(g)
        shutil.rmtree(d, ignore_errors=True)

if problems:
    for p in problems:
        print(f"DOD FAIL: {p}", file=sys.stderr)
    sys.exit(1)
print("probes: OK")
PY

# 2. Static checks: standard library only, the durable HTTP variant exists, support.Running stays durable=False.
"$python_bin" - <<'PY' || exit 1
import ast
import inspect
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path("tests").resolve()))
for path in pathlib.Path("neurons").glob("*.py"):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for node in ast.walk(tree):
        modules = []
        if isinstance(node, ast.Import):
            modules = [entry.name for entry in node.names]
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            modules = [node.module]
        for module in modules:
            if module.split(".")[0] not in sys.stdlib_module_names | {"neurons"}:
                raise SystemExit(f"DOD FAIL: core dependency outside standard library: {path}: {module}")

from server.support import Running

durable = inspect.signature(Running).parameters.get("durable")
if durable is None or durable.default is not False:
    raise SystemExit("DOD FAIL: tests/server/support.Running needs a durable keyword defaulting to False")
durable_test = pathlib.Path("tests/server/test_durable.py")
if not durable_test.exists() or "durable=True" not in durable_test.read_text(encoding="utf-8"):
    raise SystemExit("DOD FAIL: tests/server/test_durable.py with durable=True is missing")
PY

# 3. Acceptance and compatibility tests. The fault test runs first, alone, under its 120 s bound.
"$python_bin" - <<'PY' || exit 1
import importlib
import pathlib
import sys
import time
import unittest

sys.path.insert(0, str(pathlib.Path(".").resolve()))
sys.path.insert(0, str(pathlib.Path("tests").resolve()))
loader = unittest.TestLoader()


def load(names, required):
    suite = unittest.TestSuite()
    for name in names:
        try:
            module = importlib.import_module(name)
        except ImportError as error:
            raise SystemExit(f"DOD FAIL: cannot import test module {name}: {error}") from error
        tests = loader.loadTestsFromModule(module)
        if required and tests.countTestCases() < 1:
            raise SystemExit(f"DOD FAIL: empty acceptance suite: {name}")
        suite.addTests(tests)
    return suite


def run(suite, what):
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    if not result.wasSuccessful() or result.skipped:
        raise SystemExit(f"DOD FAIL: {what} failed or skipped tests")


start = time.monotonic()
run(load(["brain.test_store_faults"], True), "fault test")
elapsed = time.monotonic() - start
print(f"fault test wall time: {elapsed:.1f}s")
if elapsed >= 120:
    raise SystemExit(f"DOD FAIL: fault test took {elapsed:.1f}s, bound is 120s")

required = ["brain.test_store_integrity", "brain.test_store_lock", "server.test_durable"]
compat = ["brain.test_store", "brain.test_graph", "brain.test_episodes", "brain.test_knowledge", "brain.test_trust",
          "brain.test_tutor_use_case", "test_graph", "test_privacy", "server.test_knowledge",
          "server.test_admin_facts", "server.test_trust", "server.test_mcp"]
suite = load(required, True)
suite.addTests(load(compat, False))
run(suite, "acceptance or compatibility tests")
PY

# 4. Docs.
"$python_bin" - <<'PY' || exit 1
from pathlib import Path

for doc in ("neurons/README.md", "neurons/CHANGELOG.md"):
    text = Path(doc).read_text(encoding="utf-8")
    for phrase in ("BrainLockedError", "CorruptLogError", "torn"):
        if phrase not in text:
            raise SystemExit(f"DOD FAIL: {doc} does not mention {phrase}")
deploy = Path("docs/DEPLOY_AWS.md").read_text(encoding="utf-8")
if not any("UNVERIFIED" in line and "EFS" in line and "lock" in line.lower() for line in deploy.splitlines()):
    raise SystemExit("DOD FAIL: docs/DEPLOY_AWS.md has no line marking EFS advisory locks as UNVERIFIED")
PY

echo "DOD PASS"
