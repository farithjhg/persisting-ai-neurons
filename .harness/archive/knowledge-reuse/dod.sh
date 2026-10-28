#!/usr/bin/env bash
set -euo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"

fail() { printf 'DOD FAIL: %s\n' "$*" >&2; exit 1; }

test -s apps/console/test/reuse-flow.test.mjs || fail 'realistic console reuse-flow acceptance suite is absent'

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

"$python_bin" - <<'PY' || exit 1
import ast
import importlib
import pathlib
import sys
import unittest

import neurons

facade = getattr(neurons, "KnowledgeBrain", None)
if facade is None:
    raise SystemExit("DOD FAIL: neurons.KnowledgeBrain is absent; the approved knowledge-reuse behavior is not implemented")
for operation in ("observe", "publish", "revoke", "resolve", "feedback"):
    if not callable(getattr(facade, operation, None)):
        raise SystemExit(f"DOD FAIL: KnowledgeBrain.{operation} is absent")
if "KnowledgeBrain" not in neurons.__all__:
    raise SystemExit("DOD FAIL: KnowledgeBrain is not a public export")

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

sys.path.insert(0, str(pathlib.Path("tests").resolve()))
loader = unittest.TestLoader()
suite = unittest.TestSuite()
for module_name in ("brain.test_knowledge", "brain.test_reuse_evaluation", "server.test_knowledge"):
    try:
        module = importlib.import_module(module_name)
    except ImportError as error:
        raise SystemExit(f"DOD FAIL: cannot import required test module {module_name}: {error}") from error
    tests = loader.loadTestsFromModule(module)
    if tests.countTestCases() < 1:
        raise SystemExit(f"DOD FAIL: empty acceptance suite: {module_name}")
    suite.addTests(tests)
result = unittest.TextTestRunner(verbosity=2).run(suite)
if not result.wasSuccessful() or result.skipped:
    raise SystemExit("DOD FAIL: acceptance tests failed or were skipped")
PY

"$python_bin" examples/returns/evaluate.py --offline --check || fail 'offline quality/safety/routing experiment'
npm --prefix clients/typescript test || fail 'TypeScript build or tests'

reuse_log=$(mktemp)
trap 'rm -f "$reuse_log"' EXIT
node apps/console/node_modules/tsx/dist/cli.mjs --test --test-reporter=tap apps/console/test/reuse-flow.test.mjs | tee "$reuse_log"
grep -Eq '^# tests [1-9][0-9]*$' "$reuse_log" || fail 'empty console reuse-flow suite'
if grep -Eq '^# (fail|cancelled|skipped) [1-9][0-9]*$' "$reuse_log"; then
    fail 'console reuse-flow tests failed, cancelled or skipped'
fi
npm --prefix apps/console test || fail 'console compatibility tests'
node apps/console/node_modules/tsx/dist/cli.mjs apps/console/test/live-demo-browser.mjs || fail 'two-use-case browser acceptance'

"$python_bin" - <<'PY' || exit 1
from pathlib import Path

path = Path("docs/KNOWLEDGE_REUSE.md")
if not path.is_file():
    raise SystemExit("DOD FAIL: knowledge-reuse contract/readiness documentation is absent")
text = path.read_text(encoding="utf-8").lower()
for phrase in ("answer", "refresh", "clarify", "reason", "provenance", "trusted", "cold", "warm",
               "acquisition", "not established", "production"):
    if phrase not in text:
        raise SystemExit(f"DOD FAIL: contract/readiness documentation must discuss {phrase!r}")
PY

printf '%s\n' 'DOD PASS: offline pilot engineering gates only; live economic and production readiness are NOT ESTABLISHED by this command'