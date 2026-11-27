"""A/B: do Claude Code sessions on this repository do better with the repo brain than without it?

    python3 -m evals.ab.run [--tasks evals/ab/tasks.jsonl] [--repeats 3] [--model M]          plan only (default)
    python3 -m evals.ab.run --run ...                                                       runs it: costs API money

Each task runs ``--repeats`` times in each arm, in a fresh ``git worktree`` of ``HEAD`` (never this working tree):

- **brain**: the repository as it is: hooks on, one brain per arm (``NEURONS_REPO_BRAIN``) carried across the arm's
  tasks in order, so later tasks benefit from what earlier ones taught;
- **control**: the same worktree with the repo-brain hooks removed from ``.claude/settings.json``.

A session is ``claude -p <prompt> --output-format json --permission-mode acceptEdits`` with the tools a coding task
needs. After it, the task's ``verify`` command runs in the worktree: exit 0 is success. Recorded per run: success,
cost (USD), turns, wall time, and in the brain arm the vetoes. ``results.jsonl`` gets one line per run and
``summary.json`` the per-arm means.

Small samples mislead: a verdict needs dozens of tasks that resemble real work (the three in ``tasks.jsonl`` are
examples of the shapes that matter: a scoped edit, a guarded file, a change whose right check is not the obvious one).
"""

import argparse
import json
import os
import shutil
import statistics
import subprocess
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TOOLS = "Read,Edit,Write,Glob,Grep,Bash(python3:*),Bash(npm:*),Bash(git status:*),Bash(git diff:*)"


def load(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def worktree(arm):
    base = tempfile.mkdtemp(prefix=f"ab-{arm}-")
    tree = os.path.join(base, "repo")
    subprocess.run(["git", "worktree", "add", "--detach", "-q", tree, "HEAD"], cwd=ROOT, check=True)
    if arm == "control":
        path = os.path.join(tree, ".claude", "settings.json")
        with open(path, encoding="utf-8") as f:
            settings = without_brain_hooks(json.load(f))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
    return base, tree


def without_brain_hooks(settings):
    """``settings`` with every repo-brain hook removed; every other hook (the harness gate's) kept."""
    hooks = {}
    for event, entries in settings.get("hooks", {}).items():
        kept = [e for e in entries if "examples.repo_brain.hook" not in json.dumps(e)]
        if kept:
            hooks[event] = kept
    return dict(settings, hooks=hooks)


def head_has_brain_hooks():
    shown = subprocess.run(["git", "show", "HEAD:.claude/settings.json"], cwd=ROOT, capture_output=True, text=True)
    return shown.returncode == 0 and "examples.repo_brain.hook pre" in shown.stdout


def remove(base, tree):
    subprocess.run(["git", "worktree", "remove", "--force", tree], cwd=ROOT, capture_output=True)
    shutil.rmtree(base, ignore_errors=True)


def session(task, tree, brain, model):
    command = ["claude", "-p", task["prompt"], "--output-format", "json", "--permission-mode", "acceptEdits",
               "--allowedTools", TOOLS]
    if model:
        command += ["--model", model]
    env = dict(os.environ, NEURONS_REPO_BRAIN=brain)
    started = time.time()
    proc = subprocess.run(command, cwd=tree, capture_output=True, text=True, env=env, timeout=1800)
    try:
        out = json.loads(proc.stdout)
    except ValueError:
        out = {}
    verified = subprocess.run(task["verify"], shell=True, cwd=tree, capture_output=True, timeout=1800)
    vetoes = 0
    journal = os.path.join(brain, "interactions.jsonl")
    if os.path.exists(journal):
        with open(journal, encoding="utf-8") as f:
            vetoes = sum('"vetoed"' in line for line in f)
    return {"success": verified.returncode == 0, "cost_usd": out.get("total_cost_usd"), "turns": out.get("num_turns"),
            "seconds": round(time.time() - started, 1), "vetoes_so_far": vetoes, "claude_exit": proc.returncode}


def summarize(results):
    out = {}
    for arm in ("brain", "control"):
        rows = [r for r in results if r["arm"] == arm]
        if not rows:
            continue
        mean = lambda key: round(statistics.mean(r[key] for r in rows if r[key] is not None), 4) \
            if any(r[key] is not None for r in rows) else None
        out[arm] = {"runs": len(rows), "success_rate": round(sum(r["success"] for r in rows) / len(rows), 3),
                    "cost_usd": mean("cost_usd"), "turns": mean("turns"), "seconds": mean("seconds")}
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m evals.ab.run", description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--tasks", default=os.path.join(ROOT, "evals", "ab", "tasks.jsonl"))
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--model")
    parser.add_argument("--out", default=os.path.join(ROOT, "evals", "ab", "out"))
    parser.add_argument("--run", action="store_true", help="really run the sessions (costs API money)")
    args = parser.parse_args(argv)
    tasks = load(args.tasks)
    plan = [(r, arm, t) for r in range(args.repeats) for arm in ("brain", "control") for t in tasks]
    print(f"{len(plan)} sessions: {len(tasks)} tasks x 2 arms x {args.repeats} repeats"
          + ("" if args.run else " (plan only; add --run to execute)"))
    if not args.run:
        for repeat, arm, task in plan[: 2 * len(tasks)]:
            print(f"  repeat {repeat} {arm:<7} {task['id']}")
        return 0
    if not head_has_brain_hooks():
        print("refused: HEAD's .claude/settings.json has no repo-brain hooks, so both arms would be the control; "
              "commit the repo brain first (the worktrees are made from HEAD)")
        return 2
    os.makedirs(args.out, exist_ok=True)
    results = []
    for repeat in range(args.repeats):
        for arm in ("brain", "control"):
            brain = tempfile.mkdtemp(prefix=f"ab-brain-{arm}-{repeat}-")
            try:
                for task in tasks:
                    base, tree = worktree(arm)
                    try:
                        row = dict(session(task, tree, brain, args.model), task=task["id"], arm=arm, repeat=repeat)
                    finally:
                        remove(base, tree)
                    results.append(row)
                    with open(os.path.join(args.out, "results.jsonl"), "a", encoding="utf-8") as f:
                        f.write(json.dumps(row) + "\n")
                    print(json.dumps(row))
            finally:
                shutil.rmtree(brain, ignore_errors=True)
    summary = summarize(results)
    with open(os.path.join(args.out, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
