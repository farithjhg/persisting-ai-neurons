import subprocess
import sys
import unittest

MODULES = "neurons, neurons.graph, neurons.store, neurons.privacy"


class ImportTest(unittest.TestCase):
    def test_import_loads_no_use_case(self):
        """The brain imports on its own: nothing outside the standard library and ``neurons`` comes with it,
        so no use case and no SDK."""
        code = ("import sys; before = set(sys.modules); "
                f"import {MODULES}; "
                "extra = sorted(m for m in set(sys.modules) - before "
                "              if m.split('.')[0] not in sys.stdlib_module_names and not m.startswith('neurons')); "
                "print(extra)")
        out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(out.stdout.strip(), "[]")


if __name__ == "__main__":
    unittest.main()
