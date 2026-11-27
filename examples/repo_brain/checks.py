"""Run a pack check and tell the brain, honestly, whether it caught something this change broke:

    python3 -m examples.repo_brain.checks run --check check:server-tests [--suggestion EP:s001]

A check is "red because of the change" only when it fails a test that passes on ``HEAD``. The runner knows which by
running the same check once on a clean checkout of ``HEAD`` (a temporary ``git worktree``, never the working tree or
the stash), and caches that baseline per commit in ``<brain>/baselines/``. A failure that is already there on ``HEAD``
(a missing dependency, a known-broken test) never teaches the brain anything.

With ``--suggestion``, each run is remembered for the suggestion's episode, and the suggestion is settled from real
outcomes only:

- the suggested check caught something: ``accepted`` (``signal:check-caught``);
- the suggested check ran and caught nothing, then another check caught something in the same episode: ``rejected``
  (``signal:check-missed``): the suggested check missed a defect a broader one found;
- anything else settles nothing, and the suggestion lapses at the next suggest or the close, teaching nothing.

The second rule matters: ``evals/learning.py`` shows that a brain told only about catches never moves off wrong priors
(rewarding the check it already picks can't make it switch); told about misses too, it learns the right check. A
reviewer who finds a defect the suggested check let through can still ``brain_settle`` it ``rejected`` by hand.

Test ids are read from the output of ``unittest`` (``FAIL: name (module.Class)``, ``ERROR: ...``) and ``node --test``
(``not ok N - name``). A command whose output names no test is judged by its exit status alone.
"""

import argparse
import glob
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

from .hook import Brain
from .location import shared_brain
from .seed import load_pack

UNITTEST = re.compile(r"^(?:FAIL|ERROR): (\S+) \(([^)]+)\)", re.M)
NODE = re.compile(r"^\s*not ok \d+ - (.+?)\s*$", re.M)
TIMEOUT = 1800


def command_of(check, pack=None):
    pack = pack or load_pack()
    for fact in pack["facts"]:
        if fact["id"] == check and fact["type"] == "check":
            return fact["props"]["command"]
    raise KeyError(f"no check {check!r} in pack.json")


def failures(output, status):
    """The failing test ids in a check's output; ``{"<exit N>"}`` for a red command that names none."""
    found = {f"{name} ({where})" for name, where in UNITTEST.findall(output)} | set(NODE.findall(output))
    if not found and status != 0:
        found = {f"<exit {status}>"}
    return found


def run(command, cwd):
    proc = subprocess.run(shlex.split(command), cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT)
    return proc.returncode, failures(proc.stdout + "\n" + proc.stderr, proc.returncode)


def head(root):
    return subprocess.run(["git", "rev-parse", "HEAD"], cwd=root, capture_output=True, text=True,
                          check=True).stdout.strip()


def link_installed(root, tree):
    """Symlink the ``node_modules`` installed in ``root`` (ignored by Git, so absent from a new worktree) into
    ``tree``."""
    for pattern in ("node_modules", "*/node_modules", "*/*/node_modules"):
        for installed in glob.glob(os.path.join(root, pattern)):
            rel = os.path.relpath(installed, root)
            if os.path.isdir(os.path.dirname(os.path.join(tree, rel))) and not os.path.exists(os.path.join(tree, rel)):
                os.symlink(os.path.realpath(installed), os.path.join(tree, rel))


def baseline(check, command, root, directory):
    """The failing tests of ``check`` on a clean checkout of HEAD, cached per commit."""
    sha = head(root)
    cache = os.path.join(directory, "baselines", f"{check.replace(':', '_')}@{sha}.json")
    try:
        with open(cache, encoding="utf-8") as f:
            return set(json.load(f)["failures"])
    except (OSError, ValueError, KeyError):
        pass
    temp = tempfile.mkdtemp(prefix="repo-brain-baseline-")
    tree = os.path.join(temp, "head")
    try:
        subprocess.run(["git", "worktree", "add", "--detach", "-q", tree, sha], cwd=root, check=True,
                       capture_output=True)
        link_installed(root, tree)
        _, found = run(command, tree)
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", tree], cwd=root, capture_output=True)
        shutil.rmtree(temp, ignore_errors=True)
    os.makedirs(os.path.dirname(cache), mode=0o700, exist_ok=True)
    fd = os.open(cache, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"check": check, "head": sha, "failures": sorted(found)}, f)
    return found


def _runs(directory, episode, check=None, caught=None):
    """The checks run in ``episode`` and whether each caught something (sticky); records ``check`` when given."""
    path = os.path.join(directory, "runs", f"{episode.replace(':', '_')}.json")
    try:
        with open(path, encoding="utf-8") as f:
            runs = json.load(f)
    except (OSError, ValueError):
        runs = {}
    if check is not None:
        runs[check] = bool(runs.get(check)) or bool(caught)
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(runs, f)
    return runs


def judge(check, root, directory, suggestion=None, brain=None):
    """Run ``check`` here and on HEAD and, with ``suggestion``, settle it from what the runs show (see the module).
    Returns a report."""
    command = command_of(check)
    status, now = run(command, root)
    base = baseline(check, command, root, directory)
    new = sorted(now - base)
    report = {"check": check, "exit": status, "failures": len(now), "already_failing_on_head": sorted(now & base),
              "new_failures": new, "caught": bool(new), "settled": None}
    if not suggestion:
        return report
    episode = suggestion.rsplit(":", 1)[0]
    runs = _runs(directory, episode, check, bool(new))
    brain = brain or Brain(directory, source="checks")
    ok, found = brain.call("brain_get_episode", {"episode": episode})
    entry = next((s for s in found.get("suggestions", []) if s.get("id") == suggestion), None) if ok else None
    if entry is None or entry.get("outcome") is not None or found.get("pending_suggestion") != suggestion:
        report["settled"] = "not settled: the suggestion is not pending"
        return report
    suggested = entry["item"]
    outcome = None
    if check == suggested and new:
        outcome = "accepted"
    elif check != suggested and new and runs.get(suggested) is False:
        outcome = "rejected"  # the suggested check ran clean and missed what this one found
    if outcome:
        ok, result = brain.call("brain_settle", {"episode": episode, "suggestion": suggestion, "outcome": outcome})
        report["settled"] = outcome if ok else f"not settled: {result.get('code')}: {result.get('error', '')}"
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m examples.repo_brain.checks", description=(__doc__ or "").split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("run", help="run a check and judge it against HEAD")
    cmd.add_argument("--check", required=True, help="a check id from pack.json, e.g. check:server-tests")
    cmd.add_argument("--suggestion", help="the brain_suggest id to settle as accepted if the check caught something")
    args = parser.parse_args(argv)
    root = os.getcwd()
    try:
        report = judge(args.check, root, shared_brain(root), args.suggestion)
    except (KeyError, subprocess.SubprocessError, OSError) as error:
        print(f"check refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 1 if report["caught"] else 0


if __name__ == "__main__":
    sys.exit(main())
