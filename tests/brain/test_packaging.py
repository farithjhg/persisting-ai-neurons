"""The library as another project gets it: built into a wheel, installed into a fresh virtual environment, and used
from a directory outside the repository, running the README's examples as written.

The wheel is built from a copy of the sources inside the fresh environment, as `pip install git+https://...` builds it
(with build isolation, so pip fetches setuptools); nothing is left behind in the repository. Without network access
to fetch the build backend, the test is skipped and says so.
"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

import neurons

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
README = os.path.join(REPO, "neurons", "README.md")


def readme_blocks():
    with open(README, encoding="utf-8") as f:
        return re.findall(r"```python\n(.*?)```", f.read(), re.S)


class PackagingTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = tempfile.mkdtemp(prefix="neurons-pkg-")
        src = os.path.join(cls.work, "src")
        os.makedirs(src)
        shutil.copy(os.path.join(REPO, "pyproject.toml"), src)
        shutil.copytree(os.path.join(REPO, "neurons"), os.path.join(src, "neurons"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        venv = os.path.join(cls.work, "venv")
        subprocess.run([sys.executable, "-m", "venv", venv], check=True, capture_output=True, timeout=300)
        cls.python = os.path.join(venv, "bin", "python")
        cls.dist = os.path.join(cls.work, "dist")
        built = subprocess.run([cls.python, "-m", "pip", "wheel", "--no-deps", "-q", "-w", cls.dist, src],
                               capture_output=True, text=True, timeout=300)
        if built.returncode != 0:
            shutil.rmtree(cls.work, ignore_errors=True)
            if re.search(r"No matching distribution found for setuptools|Could not find a version that satisfies|"
                         r"NewConnectionError|ProxyError|Temporary failure in name resolution", built.stderr):
                raise unittest.SkipTest(f"no network to fetch the build backend: {built.stderr.strip()[-300:]}")
            raise AssertionError(f"building the wheel failed: {built.stderr[-800:]}")
        cls.wheel = os.path.join(cls.dist, os.listdir(cls.dist)[0])
        subprocess.run([cls.python, "-m", "pip", "install", "-q", "--no-index", cls.wheel], check=True,
                       capture_output=True, timeout=300)
        cls.outside = os.path.join(cls.work, "elsewhere")
        os.makedirs(cls.outside)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.work, ignore_errors=True)

    def run_outside(self, code):
        return subprocess.run([self.python, "-I", "-c", code], capture_output=True, text=True, cwd=self.outside,
                              timeout=120)

    def test_the_version_is_0_1_0_everywhere(self):
        self.assertEqual(neurons.__version__, "0.1.0")
        with open(os.path.join(REPO, "pyproject.toml"), encoding="utf-8") as f:
            self.assertIn('version = "0.1.0"', f.read())
        self.assertTrue(os.path.basename(self.wheel).startswith("neurons-0.1.0-"))
        out = self.run_outside("import importlib.metadata as m, neurons; print(m.version('neurons'), neurons.__version__)")
        self.assertEqual(out.stdout.split(), ["0.1.0", "0.1.0"], out.stderr)

    def test_the_wheel_holds_only_the_brain_and_has_no_dependencies(self):
        with zipfile.ZipFile(self.wheel) as z:
            tops = {name.split("/")[0] for name in z.namelist()}
            self.assertEqual(tops, {"neurons", "neurons-0.1.0.dist-info"})
            self.assertFalse([n for n in z.namelist() if n.endswith(".py") and not n.startswith("neurons/")])
            meta = z.read("neurons-0.1.0.dist-info/METADATA").decode()
        self.assertNotIn("Requires-Dist", meta)
        self.assertIn("Requires-Python: >=3.10", meta)
        self.assertIn("EpisodeBrain", meta)  # the long description is neurons/README.md

    def test_it_imports_from_the_installed_package_with_the_episode_api(self):
        names = ["EpisodeBrain", "Vetoed", "EpisodeClosed", "AlreadySettled", "declare_constraint", "declare_signal",
                 "Graph", "open_brain", "compact", "mask", "FACT", "EPISODIC", "LEARNED"]
        out = self.run_outside(f"import neurons; print(neurons.__file__); from neurons import {', '.join(names)}")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertFalse(out.stdout.strip().startswith(REPO), out.stdout)

    def test_the_readme_says_how_to_install_and_what_is_stable(self):
        with open(README, encoding="utf-8") as f:
            text = f.read()
        for needed in ('pip install "neurons @ git+https://github.com/farithjhg/persisting-ai-neurons@v0.1.0"',
                       "git+ssh://git@github.com/farithjhg/persisting-ai-neurons", "Semantic Versioning",
                       '"format": 1', "EpisodeBrain", "CHANGELOG.md"):
            self.assertIn(needed, text)

    def test_the_readme_examples_run_as_written_outside_the_repository(self):
        blocks = readme_blocks()
        self.assertGreaterEqual(len(blocks), 2)
        out = self.run_outside("\n".join(blocks))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("vetoed: drink:flat_white", out.stdout)
        self.assertIn("next time: drink:oat_latte", out.stdout)


if __name__ == "__main__":
    unittest.main()
