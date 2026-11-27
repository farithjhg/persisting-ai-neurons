"""Does the repo brain learn to suggest the check that catches defects? An offline evaluation of the learning loop.

    python3 -m evals.learning [--episodes 300] [--seeds 20] [--json]

A simulated stream of tasks runs through the real brain (the repo pack, ``EpisodeBrain``, the signals, decay with a
clock that advances two hours per task). Each task touches one area; with probability ``DEFECT`` it carries a defect.
The agent asks ``suggest`` for that area's checks (the pack's priors as candidates), runs the winner, and settles by
the repo brain's outcome rule: ``accepted`` if the check caught the defect, ``rejected`` if a defect got past a green
check (the reviewer found it), otherwise ``lapsed``.

The ground truth (which check catches which area's defects how often) is chosen so that the pack's priors are wrong for
some areas and right for others. Reported per policy, over the last third of the stream:

- **brain**: the suggestion as the brain ranks it (priors plus what it learned);
- **priors**: the pack's priors alone, never learning (what an agent without the brain would follow);
- **oracle**: the check with the best true catch rate.

The brain learns from catches (``accepted``) and from defects a reviewer finds after a green check (``rejected``).
Reviewers don't find every miss, so the brain is run with reviewers finding all, half and none of them, and with no
reviewers but the check runner's cross-check (``examples/repo_brain/checks.py``): when the suggested check runs clean,
``check:all-tests`` runs too, and a defect it catches settles the suggestion ``rejected``.

The share of defects caught is the measure. Seeds vary the stream; the spread is reported. Nothing here is tuned to
make the brain look good: if learning doesn't beat the priors, this says so.
"""

import argparse
import json
import random
import shutil
import statistics
import tempfile

from neurons import EpisodeBrain, open_brain

from examples.repo_brain.seed import load_pack, seed

DEFECT = 0.5
TRUTH = {  # P(check catches a defect in area): priors wrong for neurons-store/apps, right for neurons-api/docs
    "area:neurons-store": {"check:brain-tests": 0.25, "check:all-tests": 0.55, "check:server-tests": 0.85},
    "area:neurons-api": {"check:server-tests": 0.85, "check:all-tests": 0.80, "check:brain-tests": 0.10},
    "area:apps": {"check:console-tests": 0.15, "check:all-tests": 0.30, "check:dod": 0.70},
    "area:docs": {"check:dod": 0.60, "check:all-tests": 0.20},
}


def priors(pack, area):
    return [{"item": s["dst"], "prior": s["weight"]} for s in pack["synapses"]
            if s["src"] == area and s["rel"] == "verified_by" and s["dst"] in TRUTH[area]]


def run(episodes, seed_value, learn=True, review=1.0, cross=False):
    rng = random.Random(seed_value)
    directory = tempfile.mkdtemp(prefix="eval-learning-")
    clock = [1_800_000_000.0]
    try:
        graph = open_brain(directory, durable=False, clock=lambda: clock[0])
        seed(graph)
        brain, pack = EpisodeBrain(graph), load_pack()
        outcomes = []
        for _ in range(episodes):
            clock[0] += 7200
            area = rng.choice(sorted(TRUTH))
            candidates = priors(pack, area)
            ep = brain.open_episode("eval")
            suggestion = brain.suggest(ep, "checks", candidates, for_item=area)
            chosen = suggestion["winner"]["item"] if learn else max(candidates, key=lambda c: c["prior"])["item"]
            defect = rng.random() < DEFECT
            caught = defect and rng.random() < TRUTH[area][chosen]
            found_later = defect and not caught and rng.random() < review  # a reviewer finds the missed defect
            if cross and defect and not caught and chosen != "check:all-tests":  # the runner's broader check
                found_later = found_later or rng.random() < TRUTH[area]["check:all-tests"]
            outcome = "accepted" if caught else ("rejected" if found_later else "lapsed")
            if learn and outcome != "lapsed":
                brain.settle(ep, suggestion["suggestion"], outcome)
            brain.close_episode(ep, "complete")
            if defect:
                outcomes.append(caught)
        graph.log.close()
        tail = outcomes[-len(outcomes) // 3:]
        return sum(tail) / len(tail)
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def oracle():
    """The defect catch rate of always running each area's best check (areas are drawn uniformly)."""
    return statistics.mean(max(t.values()) for t in TRUTH.values())


REVIEWS = (1.0, 0.5, 0.0)  # share of missed defects a reviewer finds (and so settles ``rejected``)


def evaluate(episodes=300, seeds=20):
    summary = lambda xs: {"mean": round(statistics.mean(xs), 3), "min": round(min(xs), 3), "max": round(max(xs), 3)}
    brain = {str(r): summary([run(episodes, s, review=r) for s in range(seeds)]) for r in REVIEWS}
    fixed = summary([run(episodes, s, learn=False) for s in range(seeds)])
    cross = summary([run(episodes, s, review=0.0, cross=True) for s in range(seeds)])
    return {"episodes": episodes, "seeds": seeds, "brain_by_review": brain, "brain_cross_check": cross, "priors": fixed,
            "oracle": round(oracle(), 3)}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m evals.learning", description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--episodes", type=int, default=300)
    parser.add_argument("--seeds", type=int, default=20)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = evaluate(args.episodes, args.seeds)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"defects caught, last third of {args.episodes} tasks, {args.seeds} seeds:")
        row = lambda name, r: print(f"  {name:<34} {r['mean']:.1%}  (min {r['min']:.1%}, max {r['max']:.1%})")
        for review, r in result["brain_by_review"].items():
            row(f"brain, reviewers find {float(review):.0%} of misses", r)
        row("brain, no reviewers, cross-check", result["brain_cross_check"])
        row("priors only (no brain)", result["priors"])
        print(f"  {'oracle (best check per area)':<34} {result['oracle']:.1%}")


if __name__ == "__main__":
    main()
