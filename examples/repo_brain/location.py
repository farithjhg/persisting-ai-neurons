"""Where the repository's one brain lives: inside the Git directory every worktree shares, so all worktrees and all
sessions use (and teach) the same brain, it is never committed, and it outlives any worktree.

    <git common dir>/neurons/repo-brain      e.g. .git/neurons/repo-brain in the main checkout

Outside a Git checkout it falls back to ``./.neurons/repo-brain``. ``NEURONS_REPO_BRAIN`` overrides both.
"""

import os
import subprocess

ENV = "NEURONS_REPO_BRAIN"


def shared_brain(cwd=None):
    """The repo brain's directory for the checkout at ``cwd`` (default: the current directory)."""
    if os.environ.get(ENV):
        return os.path.abspath(os.environ[ENV])
    try:
        common = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=cwd,
                                capture_output=True, text=True, timeout=10, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        common = ""
    if common:
        return os.path.join(common, "neurons", "repo-brain")
    return os.path.abspath(os.path.join(cwd or ".", ".neurons", "repo-brain"))
