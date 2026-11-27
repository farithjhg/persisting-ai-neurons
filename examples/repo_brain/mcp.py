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

# The tools a coding agent on this repository needs, and nothing else: the brain's own audit found the trust and
# knowledge tools (the restaurant's) never fired here, nor list/advance/withdraw. Fewer tools, easier choices.
TOOLS = ("brain_status,brain_query,brain_open_episode,brain_get_episode,brain_record,brain_suggest,brain_commit,"
         "brain_settle,brain_close_episode")
HOOK = "In this repository the edit hook does this for you on the first edit; call it only where no hook runs."
NOTES = {
    "brain_open_episode": HOOK,
    "brain_commit": "In this repository the edit hook commits each edited file's area; call it yourself only for an "
                    "area you'll change without the edit tools.",
    "brain_close_episode": "In this repository the session's end closes the hook's episode.",
    "brain_record": "Here: kind must_not_change with scope:<area> mentions protects an area for this task.",
    "brain_suggest": "Here: need checks, for the area, candidates the area's check:* with their verified_by priors.",
    "brain_settle": "Here, prefer python3 -m examples.repo_brain.checks run --check <it> --suggestion <id>: it settles "
                    "from the run, judged against HEAD.",
}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not any(a in ("--brain", "--url") or a.startswith(("--brain=", "--url=")) for a in argv):
        argv = ["--brain", shared_brain(), "--shared", "--name", "repo-brain", *argv]
    _main(argv, prepare=seed, prog="python -m examples.repo_brain.mcp", description=(__doc__ or "").split("\n\n")[0],
          journal_name="interactions.jsonl", tools=TOOLS, notes=NOTES)


if __name__ == "__main__":
    main()
