"""Give a fresh repo brain the history a real one would have: lessons taught the way the check runner teaches them.

A lesson ``{"area": A, "check": C}`` says: in past sessions on area A, the checks the brain suggested ran clean and C
then caught a defect they missed. Priming replays that history through the same calls a session makes (the hook's
open, commit and ``brain_suggest``, then ``brain_settle``): while the brain's winner for A is not C, the winner is
settled ``rejected`` (``signal:check-missed``); once C wins, it is settled ``accepted`` (``signal:check-caught``), and
that is repeated ``accepted`` times (by default ``LONG_TERM_EPISODES``, so hygiene finds the lesson
sound, not a thin-evidence flip). Each step is its own closed episode, so the evidence is as many episodes as a real
brain would need.

The A/B's brain arm starts from a primed brain, so the experiment asks whether a brain that already knows something
the model can't see in the code helps the session, not whether one session can teach it (``evals/learning.py``
measures learning).
"""

import json
import sys

from neurons.graph import LONG_TERM_EPISODES

from examples.repo_brain.hook import Brain, checks_for
from examples.repo_brain.seed import load_pack

MAX_EPISODES = 40


def prime(directory, lessons, accepted=LONG_TERM_EPISODES):
    """Teach ``lessons`` (``[{"area", "check"}]``) to the brain in ``directory``. Returns, per lesson, the episodes it
    took and the final ranking."""
    brain, pack, report = Brain(directory, source="prime"), load_pack(), []
    for lesson in lessons:
        area, check = lesson["area"], lesson["check"]
        candidates = checks_for(area, pack)
        if check not in {c["item"] for c in candidates}:
            raise ValueError(f"{check} is not a candidate for {area}: add a verified_by prior to pack.json first")
        caught, episodes, ranked = 0, 0, []
        while caught < accepted:
            if episodes >= MAX_EPISODES:
                raise RuntimeError(f"{check} never won for {area} in {MAX_EPISODES} episodes")
            episodes += 1
            _, opened = brain.call("brain_open_episode", {"kind": "session", "context": {"session": "prime"}})
            episode = opened["id"]
            brain.call("brain_commit", {"episode": episode, "item": area})
            _, found = brain.call("brain_suggest", {"episode": episode, "need": "checks", "for": area,
                                                     "candidates": candidates})
            winner = found["winner"]["item"]
            outcome = "accepted" if winner == check else "rejected"
            brain.call("brain_settle", {"episode": episode, "suggestion": found["suggestion"], "outcome": outcome})
            caught += outcome == "accepted"
            brain.call("brain_close_episode", {"episode": episode, "outcome": "primed"})
        _, opened = brain.call("brain_open_episode", {"kind": "session", "context": {"session": "prime-check"}})
        brain.call("brain_commit", {"episode": opened["id"], "item": area})
        _, found = brain.call("brain_suggest", {"episode": opened["id"], "need": "checks", "for": area,
                                                 "candidates": candidates})
        ranked = [(r["item"], r["score"]) for r in found["ranked"]]
        brain.call("brain_close_episode", {"episode": opened["id"], "outcome": "primed"})
        report.append({"area": area, "check": check, "episodes": episodes, "ranked": ranked})
    return report


def load_lessons(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)["lessons"]


def load_knowledge(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f).get("knowledge", [])


def prime_knowledge(directory, knowledge, root):
    """Propose each knowledge lesson through ``examples.repo_brain.learn``, as a session's stop hook would have: it is
    published only if its check holds now. Returns the proposal reports."""
    from examples.repo_brain.learn import propose
    reports = []
    for lesson in knowledge:
        check = lesson["check"].replace("{python}", sys.executable)
        reports.append(propose(lesson["key"], lesson["text"], check, lesson["expect"], root, directory, record=False))
    return reports
