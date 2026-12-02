"""Brain-only tests: the ``neurons`` package exercised on a fake domain, with no waiter and no restaurant."""

import os

# A test never touches the brain or hook trace of the session that runs it (an A/B arm, a developer's shared brain).
for _name in ("NEURONS_REPO_BRAIN", "NEURONS_HOOK_TRACE"):
    os.environ.pop(_name, None)
