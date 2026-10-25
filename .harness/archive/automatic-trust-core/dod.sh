#!/usr/bin/env bash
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

"$python_bin" - <<'PY' || exit 1
import ast
import importlib
import pathlib
import sys
import unittest

import neurons

facade = getattr(neurons, "TrustBrain", None)
if facade is None or "TrustBrain" not in neurons.__all__:
    raise SystemExit("DOD FAIL: neurons.TrustBrain is absent or not exported")
for operation in ("declare_key", "ground_document", "capture", "evidence", "answer", "stats"):
    if not callable(getattr(facade, operation, None)):
        raise SystemExit(f"DOD FAIL: TrustBrain.{operation} is absent")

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

trial = pathlib.Path("examples/baas_trial/trial.py").read_text(encoding="utf-8")
for private in ("def _evaluate", "def _transition", "def _mature"):
    if private in trial:
        raise SystemExit(f"DOD FAIL: trial still owns private trust policy ({private})")

sys.path.insert(0, str(pathlib.Path("tests").resolve()))
loader = unittest.TestLoader()
suite = unittest.TestSuite()
required = ("brain.test_trust", "server.test_trust", "brain.test_baas_trial")
compat = ("brain.test_knowledge", "brain.test_store", "brain.test_graph", "brain.test_episodes",
          "server.test_knowledge", "server.test_routes", "server.test_auth", "server.test_mcp",
          "server.test_admin_facts", "server.test_errors")
for module_name in required + compat:
    try:
        module = importlib.import_module(module_name)
    except ImportError as error:
        raise SystemExit(f"DOD FAIL: cannot import test module {module_name}: {error}") from error
    tests = loader.loadTestsFromModule(module)
    if module_name in required and tests.countTestCases() < 1:
        raise SystemExit(f"DOD FAIL: empty acceptance suite: {module_name}")
    suite.addTests(tests)
result = unittest.TextTestRunner(verbosity=1).run(suite)
if not result.wasSuccessful() or result.skipped:
    raise SystemExit("DOD FAIL: acceptance or compatibility tests failed or were skipped")
PY

grep -Eq 'trust' clients/typescript/src/index.ts || fail 'TypeScript SDK has no trust operations'
npm --prefix clients/typescript test || fail 'TypeScript build or tests'

"$python_bin" - <<'PY' || exit 1
from pathlib import Path

text = Path("docs/BRAIN_AS_A_SERVICE.md").read_text(encoding="utf-8").lower()
if "implementation status" not in text:
    raise SystemExit("DOD FAIL: BRAIN_AS_A_SERVICE.md has no implementation status section")
for phrase in ("trustbrain", "provisional", "not established", "e3", "storage"):
    if phrase not in text:
        raise SystemExit(f"DOD FAIL: implementation status does not mention '{phrase}'")
if "trust" not in Path("neurons/CHANGELOG.md").read_text(encoding="utf-8").lower():
    raise SystemExit("DOD FAIL: changelog does not record the trust core")
PY

echo "DOD PASS"
