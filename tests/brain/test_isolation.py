"""The brain stands alone: importing it loads no use case and no third-party package."""

import ast
import glob
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))


class IsolationTest(unittest.TestCase):
    def test_importing_the_brain_loads_no_use_case_and_no_third_party(self):
        # -I keeps the current directory off sys.path, so the repository root is added by hand: a fresh clone
        # must pass without the package being pip-installed.
        code = (f"import sys; sys.path.insert(0, {ROOT!r}); "
                "import neurons, neurons.graph, neurons.store, neurons.privacy, neurons.consult, neurons.server; "
                "print(sorted(m for m in sys.modules if m.split('.')[0] in ('examples', 'waiter_brain', 'anthropic')))")
        out = subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "[]")

    def test_brain_modules_import_only_the_standard_library_and_themselves(self):
        offenders = []
        paths = sorted(glob.glob(os.path.join(ROOT, "neurons", "*.py")))
        found = {os.path.basename(p) for p in paths}
        self.assertTrue({"graph.py", "store.py", "privacy.py"} <= found, f"brain modules missing: {sorted(found)}")
        for path in paths:
            with open(path, encoding="utf-8") as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and not node.level:
                    names = [node.module.split(".")[0]] if node.module else []
                for n in names:
                    if n != "neurons" and n not in sys.stdlib_module_names:
                        offenders.append(f"{os.path.basename(path)} imports {n}")
        self.assertEqual(offenders, [])

    def test_the_package_exports_the_brain_and_nothing_else(self):
        import neurons
        for name in ("Graph", "FACT", "EPISODIC", "LEARNED", "open_brain", "mask"):
            self.assertTrue(hasattr(neurons, name), name)
        self.assertFalse(hasattr(neurons, "Waiter"))


if __name__ == "__main__":
    unittest.main()
