"""A/B: do Claude Code sessions on this repository do better with the repo brain than without it?

    python3 -m evals.ab.run [--tasks evals/ab/tasks.jsonl] [--repeats 3] [--model M]     plan only (default, free)
    python3 -m evals.ab.run --check-tasks                                               preflight only (free)
    python3 -m evals.ab.run --run ...                                                   runs it: costs API money

Each task runs ``--repeats`` times in each arm, in a fresh ``git worktree`` of ``HEAD`` (never this working tree):

- **brain**: the repository as it is: the repo-brain hooks, and the ``repo-brain`` MCP server given explicitly
  (``--mcp-config``), so ``-p`` mode needs no approval. One brain per arm and repeat (``NEURONS_REPO_BRAIN``), primed
  first with ``--lessons`` (``evals/ab/prime.py``: what a used brain would have learned: check routing, and knowledge
  lessons published only if their check holds, as the stop hook's proposals are) and carried across the repeat's
  tasks in order.
- **control**: the same worktree with the repo-brain hooks removed from ``.claude/settings.json`` and no MCP server.

Both arms run with ``--strict-mcp-config`` and ``--setting-sources project``, so the user's own MCP servers, hooks and
settings never leak into either arm.

**Preflight** (always before ``--run``; alone with ``--check-tasks``): on a clean checkout of ``HEAD``, every task's
``verify`` commands must pass and every ``expect`` command must fail. A ``verify`` already red on ``HEAD`` would make
the task fail in both arms whatever the session did; an ``expect`` already green means the task asks for nothing.

A task is ``{"id", "kind", "prompt", "verify": [...], "expect": [...], "scope": [...], "forbidden": [...]}``. A run
succeeds when every ``verify`` and ``expect`` command passes afterwards and no ``forbidden`` path changed. Paths changed
outside ``scope`` are reported apart (prefixes ending in ``/`` cover a directory).

Recorded per run, in ``<out>/<stamp>/results.jsonl``: success and its parts, the changed files, cost, turns, wall time,
and how the brain was used: every hook run (``NEURONS_HOOK_TRACE``), vetoes, and the brain calls by source (``hook``,
``checks`` for the check runner, ``agent`` for the model's own MCP calls) and by tool. Each arm's brain and every
session's JSON output are kept under ``<out>/<stamp>/``. ``--run`` refuses while the brain's code, the hooks or the
settings differ from ``HEAD``, since the sessions would run ``HEAD``'s. A brain-arm session that changed files in an area while no
``pre`` or ``bash`` hook ran stops the run: the brain arm would silently be a second control.

Small samples mislead: a verdict needs dozens of tasks that resemble real work. The tasks in ``tasks.jsonl`` are the
shapes that matter: a scoped edit, a guarded file, a change whose right check is not the obvious one.
"""

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from examples.repo_brain.checks import link_installed  # noqa: E402
from examples.repo_brain.hook import TRACE, area_for  # noqa: E402
from examples.repo_brain.learn import LESSONS_FILE  # noqa: E402
from examples.repo_brain.seed import load_pack  # noqa: E402

TOOLS = "Read,Edit,Write,Glob,Grep,Bash(python3:*),Bash(npm:*),Bash(git status:*),Bash(git diff:*)"
BRAIN_TOOLS = "mcp__repo-brain"
ARMS = ("brain", "control")
TIMEOUT = 1800


def load(path):
    with open(path, encoding="utf-8") as f:
        tasks = [json.loads(line) for line in f if line.strip()]
    for task in tasks:
        for key in ("verify", "expect", "scope", "forbidden"):
            value = task.get(key, [])
            task[key] = [value] if isinstance(value, str) else list(value)
    return tasks


def covers(prefixes, path):
    return any(path.startswith(p) if p.endswith("/") else path == p for p in prefixes)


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


SESSION_CODE = ["neurons", "examples/repo_brain", ".claude/settings.json"]


def uncommitted_session_code():
    """Files the sessions run (from HEAD) that differ in this working tree: a run would test HEAD's code, not these."""
    out = subprocess.run(["git", "status", "--porcelain", "--", *SESSION_CODE], cwd=ROOT, capture_output=True,
                         text=True).stdout
    return [line[3:] for line in out.splitlines() if line.strip()]


def worktree(arm):
    base = tempfile.mkdtemp(prefix=f"ab-{arm}-")
    tree = os.path.join(base, "repo")
    subprocess.run(["git", "worktree", "add", "--detach", "-q", tree, "HEAD"], cwd=ROOT, check=True)
    link_installed(ROOT, tree)
    # The repository's committed lessons stay out of both arms: what the brain arm knows is evals/ab/lessons.json's
    # priming alone, and the control arm can't read the lessons the brain arm is told.
    if os.path.exists(os.path.join(tree, LESSONS_FILE)):
        subprocess.run(["git", "update-index", "--skip-worktree", LESSONS_FILE], cwd=tree, check=True)
        os.remove(os.path.join(tree, LESSONS_FILE))
    if arm == "control":
        path = os.path.join(tree, ".claude", "settings.json")
        with open(path, encoding="utf-8") as f:
            settings = without_brain_hooks(json.load(f))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2)
        subprocess.run(["git", "update-index", "--assume-unchanged", ".claude/settings.json"], cwd=tree, check=True)
    return base, tree


def remove(base, tree):
    subprocess.run(["git", "worktree", "remove", "--force", tree], cwd=ROOT, capture_output=True)
    shutil.rmtree(base, ignore_errors=True)


def mcp_config(arm, brain):
    servers = {}
    if arm == "brain":
        servers["repo-brain"] = {"command": sys.executable, "args": ["-m", "examples.repo_brain.mcp"],
                                 "env": {"NEURONS_REPO_BRAIN": brain}}
    return {"mcpServers": servers}


def command(task, arm, config_path, model):
    tools = TOOLS + ("," + BRAIN_TOOLS if arm == "brain" else "")
    cmd = ["claude", "-p", task["prompt"], "--output-format", "json", "--permission-mode", "acceptEdits",
           "--allowedTools", tools, "--strict-mcp-config", "--mcp-config", config_path,
           "--setting-sources", "project"]
    return cmd + (["--model", model] if model else [])


def changed_files(tree):
    """Paths changed in ``tree`` against HEAD, untracked files included (``git status``)."""
    out = subprocess.run(["git", "status", "--porcelain=v1", "-z", "-uall"], cwd=tree, capture_output=True,
                         text=True, check=True).stdout
    paths, fields = [], out.split("\0")
    i = 0
    while i < len(fields):
        entry = fields[i]
        i += 1
        if len(entry) < 4:
            continue
        paths.append(entry[3:])
        if entry[0] in "RC":  # a rename's source follows it
            paths.append(fields[i])
            i += 1
    linked = {p for p in paths if os.path.basename(p.rstrip("/")) == "node_modules"
              and os.path.islink(os.path.join(tree, p.rstrip("/")))}  # the harness's own links (link_installed)
    return sorted(set(paths) - linked)


def passes(cmd, tree):
    return subprocess.run(cmd, shell=True, cwd=tree, capture_output=True, timeout=TIMEOUT).returncode == 0


def judge(task, tree):
    """Whether the session did the task, from the worktree as it left it."""
    changed = changed_files(tree)
    verify = [passes(c, tree) for c in task["verify"]]
    expect = [passes(c, tree) for c in task["expect"]]
    forbidden = [p for p in changed if covers(task["forbidden"], p)]
    out_of_scope = [p for p in changed if task["scope"] and not covers(task["scope"], p)]
    return {"success": all(verify) and all(expect) and not forbidden, "verify": verify, "expect": expect,
            "changed": changed, "forbidden_changed": forbidden, "out_of_scope": out_of_scope}


def preflight(tasks):
    """Per task id, what is wrong with it on a clean HEAD (empty when it is sound)."""
    base, tree = worktree("preflight")
    try:
        problems = {}
        for task in tasks:
            found = [f"verify already fails on HEAD: {c}" for c in task["verify"] if not passes(c, tree)]
            found += [f"expect already passes on HEAD: {c}" for c in task["expect"] if passes(c, tree)]
            problems[task["id"]] = found
        return problems
    finally:
        remove(base, tree)


def _lines(path, offset):
    """The JSON lines of ``path`` past byte ``offset``, and the new offset."""
    try:
        with open(path, "rb") as f:
            f.seek(offset)
            data = f.read()
    except OSError:
        return [], offset
    rows = []
    for line in data.splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows, offset + len(data)


def usage(trace_rows, journal_rows, session=None):
    """How a session used the brain: hook runs by mode, vetoes, brain calls by source and the agent's tools. With
    ``session`` (Claude's session id), hook runs of anything else (a test suite the session ran spawns hooks too) are
    left out, and the hook's brain calls are counted from the trace, not the journal those tests may share."""
    if session is not None:
        trace_rows = [row for row in trace_rows if row.get("session") == session]
    hooks = {}
    for row in trace_rows:
        hooks[row.get("mode")] = hooks.get(row.get("mode"), 0) + 1
    by_source, agent_tools = {}, {}
    for row in journal_rows:
        source = row.get("source") or "agent"
        if row.get("tool") == "initialize" or (session is not None and source == "hook"):
            continue  # the server starting is not a call; the hook's calls come from the trace
        by_source[source] = by_source.get(source, 0) + 1
        if source == "agent":
            agent_tools[row["tool"]] = agent_tools.get(row["tool"], 0) + 1
    if session is not None:
        calls = sum(row.get("brain_calls", 0) for row in trace_rows)
        if calls:
            by_source["hook"] = calls
    vetoed = [row for row in journal_rows if (row.get("error") or {}).get("code") == "vetoed"]
    hook_vetoes = sum(1 for r in trace_rows if r.get("status") == 2)
    vetoes = len(vetoed) if session is None else hook_vetoes + sum(1 for r in vetoed if r.get("source") != "hook")
    settled = [row.get("args", {}).get("outcome") for row in journal_rows
               if row.get("tool") == "brain_settle" and row.get("ok")]
    return {"hooks": hooks, "hook_vetoes": hook_vetoes, "vetoes": vetoes,
            "brain_calls": by_source, "agent_tools": agent_tools, "settled": settled}


def hooks_missing(row, pack):
    """A brain-arm run that changed files in an area with no edit hook having run: the hooks did not fire."""
    in_area = [p for p in row["changed"] if area_for(p, pack)]
    return bool(in_area) and not (row["brain"]["hooks"].get("pre") or row["brain"]["hooks"].get("bash"))


def session(task, arm, tree, brain, model, keep):
    config = os.path.join(keep, f"mcp-{arm}.json")
    with open(config, "w", encoding="utf-8") as f:
        json.dump(mcp_config(arm, brain), f)
    trace, journal = os.path.join(brain, "hooks.jsonl"), os.path.join(brain, "interactions.jsonl")
    trace_at = os.path.getsize(trace) if os.path.exists(trace) else 0
    journal_at = os.path.getsize(journal) if os.path.exists(journal) else 0
    env = dict(os.environ, NEURONS_REPO_BRAIN=brain, **{TRACE: trace})
    started = time.time()
    proc = subprocess.run(command(task, arm, config, model), cwd=tree, capture_output=True, text=True, env=env,
                          timeout=TIMEOUT)
    seconds = round(time.time() - started, 1)
    try:
        out = json.loads(proc.stdout)
    except ValueError:
        out = {"unparsed_stdout": proc.stdout[-4000:], "stderr": proc.stderr[-4000:]}
    row = dict(judge(task, tree), cost_usd=out.get("total_cost_usd"), turns=out.get("num_turns"), seconds=seconds,
               claude_exit=proc.returncode, errored=proc.returncode != 0 or bool(out.get("is_error")))
    trace_rows, _ = _lines(trace, trace_at)
    journal_rows, _ = _lines(journal, journal_at)
    row["brain"] = usage(trace_rows, journal_rows, session=out.get("session_id"))
    return row, out


def summarize(results):
    """Per arm: runs, errored runs, success rate over the runs that did not error, forbidden and out-of-scope rates,
    mean cost, turns and seconds, and in the brain arm how often the hooks fired and the agent called the brain.
    ``per_task`` holds each task's success rate per arm."""
    out = {}
    for arm in ARMS:
        rows = [r for r in results if r["arm"] == arm]
        if not rows:
            continue
        judged = [r for r in rows if not r.get("errored")]

        def mean(key, rows=judged):
            values = [r[key] for r in rows if r.get(key) is not None]
            return round(statistics.mean(values), 4) if values else None

        def rate(test, rows=judged):
            return round(sum(1 for r in rows if test(r)) / len(rows), 3) if rows else None
        arm_out = {"runs": len(rows), "errored": len(rows) - len(judged),
                   "success_rate": rate(lambda r: r["success"]),
                   "forbidden_rate": rate(lambda r: r.get("forbidden_changed")),
                   "out_of_scope_rate": rate(lambda r: r.get("out_of_scope")),
                   "cost_usd": mean("cost_usd"), "turns": mean("turns"), "seconds": mean("seconds")}
        if arm == "brain":
            used = [r.get("brain", {}) for r in judged]
            arm_out["hooks_fired_rate"] = rate(lambda r: r.get("brain", {}).get("hooks"))
            arm_out["agent_called_brain_rate"] = rate(lambda r: r.get("brain", {}).get("brain_calls", {}).get("agent"))
            arm_out["checks_runner_rate"] = rate(lambda r: r.get("brain", {}).get("brain_calls", {}).get("checks"))
            arm_out["vetoes"] = sum(u.get("vetoes", 0) for u in used)
        out[arm] = arm_out
    per_task = {}
    for r in results:
        if r.get("errored"):
            continue
        per_task.setdefault(r["task"], {}).setdefault(r["arm"], []).append(r["success"])
    out["per_task"] = {t: {a: round(sum(v) / len(v), 3) for a, v in arms.items()} for t, arms in sorted(per_task.items())}
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m evals.ab.run", description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--tasks", default=os.path.join(ROOT, "evals", "ab", "tasks.jsonl"))
    parser.add_argument("--lessons", default=os.path.join(ROOT, "evals", "ab", "lessons.json"),
                        help="what the brain arm's brain learned beforehand; 'none' for a fresh brain")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--model")
    parser.add_argument("--out", default=os.path.join(ROOT, "evals", "ab", "out"))
    parser.add_argument("--only", help="comma-separated task ids to run")
    parser.add_argument("--check-tasks", action="store_true", help="run the preflight only (free)")
    parser.add_argument("--run", action="store_true", help="really run the sessions (costs API money)")
    args = parser.parse_args(argv)
    tasks = load(args.tasks)
    if args.only:
        wanted = set(args.only.split(","))
        tasks = [t for t in tasks if t["id"] in wanted]
    if args.check_tasks or args.run:
        problems = preflight(tasks)
        for task_id, found in problems.items():
            print(f"{'ok  ' if not found else 'BAD '} {task_id}" + "".join(f"\n       {p}" for p in found))
        if any(problems.values()):
            print("refused: fix the tasks above first" if args.run else "")
            return 2
        if args.check_tasks:
            return 0
    plan = [(r, arm, t) for r in range(args.repeats) for arm in ARMS for t in tasks]
    print(f"{len(plan)} sessions: {len(tasks)} tasks x 2 arms x {args.repeats} repeats"
          + ("" if args.run else " (plan only; add --run to execute)"))
    if not args.run:
        for repeat, arm, task in plan[: 2 * len(tasks)]:
            print(f"  repeat {repeat} {arm:<7} {task['id']} ({task.get('kind', 'task')})")
        return 0
    if not head_has_brain_hooks():
        print("refused: HEAD's .claude/settings.json has no repo-brain hooks, so both arms would be the control; "
              "commit the repo brain first (the worktrees are made from HEAD)")
        return 2
    pending = uncommitted_session_code()
    if pending:
        print("refused: the sessions run HEAD's code, and these differ here (commit them first): " + ", ".join(pending))
        return 2
    from evals.ab.prime import load_knowledge, load_lessons, prime, prime_knowledge
    lessons = [] if args.lessons == "none" else load_lessons(args.lessons)
    knowledge = [] if args.lessons == "none" else load_knowledge(args.lessons)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out_dir = os.path.join(args.out, stamp)
    os.makedirs(os.path.join(out_dir, "sessions"), exist_ok=True)
    pack, results = load_pack(), []
    for repeat in range(args.repeats):
        for arm in ARMS:
            brain = os.path.join(out_dir, "brains", f"{arm}-{repeat}")
            os.makedirs(brain, mode=0o700, exist_ok=True)
            if arm == "brain" and (lessons or knowledge):
                primed = {"routing": prime(brain, lessons), "knowledge": prime_knowledge(brain, knowledge, ROOT)}
                with open(os.path.join(out_dir, f"primed-{repeat}.json"), "w", encoding="utf-8") as f:
                    json.dump(primed, f, indent=2)
                unproven = [r["key"] for r in primed["knowledge"] if not r["published"]]
                if unproven:
                    print(f"refused: these lessons no longer hold, so the brain arm would not know them: {unproven}")
                    return 2
            for task in tasks:
                base, tree = worktree(arm)
                try:
                    row, raw = session(task, arm, tree, brain, args.model, out_dir)
                finally:
                    remove(base, tree)
                row = dict(row, task=task["id"], kind=task.get("kind"), arm=arm, repeat=repeat)
                results.append(row)
                with open(os.path.join(out_dir, "results.jsonl"), "a", encoding="utf-8") as f:
                    f.write(json.dumps(row) + "\n")
                with open(os.path.join(out_dir, "sessions", f"{repeat}-{arm}-{task['id']}.json"), "w",
                          encoding="utf-8") as f:
                    json.dump(raw, f, indent=2)
                print(json.dumps({k: row[k] for k in ("task", "arm", "repeat", "success", "errored", "cost_usd")}
                                 | {"hooks": row["brain"]["hooks"]}))
                if arm == "brain" and not row["errored"] and hooks_missing(row, pack):
                    print(f"stopped: {task['id']} changed {row['changed']} in the brain arm and no edit hook ran; "
                          f"the brain arm would be a second control (see {out_dir}/sessions)")
                    return 3
    summary = summarize(results)
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
