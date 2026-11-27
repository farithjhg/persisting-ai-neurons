"""MCP server for this repository's own brain: ``neurons.mcp`` over a brain seeded with ``pack.json``.

    python -m examples.repo_brain.mcp                       the shared brain (``location.shared_brain``), per call
    python -m examples.repo_brain.mcp --brain DIR [--shared]

Without ``--brain`` it serves the repository's one shared brain (in the Git directory every worktree shares) with
``--shared``: the brain is opened for each tool call only, so every session and the edit hook (``hook.py``) use and
teach the same brain at once.

Before serving, ``--brain`` gets ``seed``: the repository's areas, scopes and checks, ``constraint:task-scope``
(an area whose scope a ``must_not_change`` record mentions is refused) and ``constraint:human-only`` (the harness gate
files are refused in every episode), and the check lessons ``signal:check-caught`` / ``signal:check-missed``. Seeding
is idempotent and upgrades a brain seeded with a lower pack version. Run it without ``--enable-admin``, so an agent
can't redeclare or weaken the rules: changing them means editing ``pack.json``.

Every tool call is journaled to ``<brain>/interactions.jsonl`` (``--journal`` moves it, ``--no-journal`` turns it
off), which the Brain Console's Interactions view reads: vetoes, rankings and what a close learned included.
"""

import sys

from neurons.mcp import main as _main

from .location import shared_brain
from .seed import seed


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not any(a in ("--brain", "--url") or a.startswith(("--brain=", "--url=")) for a in argv):
        argv = ["--brain", shared_brain(), "--shared", "--name", "repo-brain", *argv]
    _main(argv, prepare=seed, prog="python -m examples.repo_brain.mcp", description=(__doc__ or "").split("\n\n")[0],
          journal_name="interactions.jsonl")


if __name__ == "__main__":
    main()
