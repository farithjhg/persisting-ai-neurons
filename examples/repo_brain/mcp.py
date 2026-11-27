"""MCP server for this repository's own brain: ``neurons.mcp`` over a brain seeded with ``pack.json``.

    python -m examples.repo_brain.mcp --brain ./.neurons/repo-brain

Before serving, ``--brain`` gets ``seed``: the repository's areas, scopes and checks, ``constraint:task-scope``
(an area whose scope a ``must_not_change`` record mentions is refused) and ``constraint:human-only`` (the harness gate
files are refused in every episode), and the check lessons ``signal:check-caught`` / ``signal:check-missed``. Seeding
is idempotent and upgrades a brain seeded with a lower pack version. Run it without ``--enable-admin``, so an agent
can't redeclare or weaken the rules: changing them means editing ``pack.json``.
"""

from neurons.mcp import main as _main

from .seed import seed


def main(argv=None):
    _main(argv, prepare=seed, prog="python -m examples.repo_brain.mcp", description=(__doc__ or "").split("\n\n")[0])


if __name__ == "__main__":
    main()
