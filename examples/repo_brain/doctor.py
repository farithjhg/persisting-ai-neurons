"""Is the repo brain set up and healthy here? One command, every check, and the fix for each one that fails:

    python3 -m examples.repo_brain.doctor [--json]

It checks Python, the Git checkout and the shared brain's location, the brain's integrity (``verify``) and pack
version, whether a server holds its lock for a whole session, the hooks in ``.claude/settings.json``, the
``repo-brain`` server in ``.mcp.json`` and whether Claude Code has been allowed to start it, and the console's
dependencies. It reads only: nothing is written, and the brain's lock is taken for an instant at most.
Exit status 0 when nothing is wrong, 1 otherwise.
"""

import argparse
import json
import os
import re
import sys

from neurons import store

from .location import shared_brain
from .seed import load_pack


def _check(name, ok, detail, fix=None, warn=False):
    return {"check": name, "status": "ok" if ok else ("warn" if warn else "fail"), "detail": detail,
            "fix": None if ok else fix}


def _approved(root):
    """Whether Claude Code may start the project's repo-brain server, from the settings it reads; None if unknown."""
    for path in (os.path.join(root, ".claude", "settings.local.json"), os.path.join(root, ".claude", "settings.json")):
        try:
            with open(path, encoding="utf-8") as f:
                settings = json.load(f)
        except (OSError, ValueError):
            continue
        if settings.get("enableAllProjectMcpServers") or "repo-brain" in settings.get("enabledMcpjsonServers", []):
            return True
    try:
        with open(os.path.expanduser("~/.claude.json"), encoding="utf-8") as f:
            projects = json.load(f).get("projects", {})
    except (OSError, ValueError):
        return None
    project = projects.get(os.path.realpath(root)) or projects.get(root)
    if project is None:
        return None
    return bool(project.get("enableAllProjectMcpServers")) or "repo-brain" in project.get("enabledMcpjsonServers", [])


def diagnose(root):
    results = []
    results.append(_check("python", sys.version_info >= (3, 10), sys.version.split()[0],
                          "install Python 3.10 or later as python3"))
    directory = shared_brain(root)
    in_git = os.path.join(".git", "neurons") in directory or os.environ.get("NEURONS_REPO_BRAIN")
    results.append(_check("brain location", bool(in_git), directory,
                          "run inside the Git checkout so every worktree shares one brain", warn=True))
    if os.path.isdir(directory):
        report = store.verify(directory)
        results.append(_check("brain integrity", report["ok"],
                              f"{report['events']} events, snapshot {report['snapshot']}"
                              + (f"; {report['unchecked_lines']} lines from before checksums" if report["unchecked_lines"] else ""),
                              f"{'; '.join(report['problems'])} -- see python3 -m neurons.maintain repair --brain {directory}"))
        try:
            lock = store._DirectoryLock(directory)
            lock.release()
            results.append(_check("brain lock", True, "free between calls"))
        except store.BrainLockedError:
            results.append(_check("brain lock", False, "held: a server opened it without --shared",
                                  "restart that server with --shared (.mcp.json's repo-brain does), or stop it",
                                  warn=True))
        try:
            graph = store.open_brain(directory, read_only=True)
            manifest = graph.node("pack:repo")
            seeded = manifest.props.get("version") if manifest else None
            current = load_pack()["version"]
            results.append(_check("pack version", seeded == current, f"brain {seeded}, pack.json {current}",
                                  "start the repo-brain server once (or any hook) to reseed", warn=True))
        except Exception as error:  # reported, not raised: the doctor never crashes on what it diagnoses
            results.append(_check("pack version", False, f"{type(error).__name__}: {error}"))
    else:
        results.append(_check("brain", False, "not created yet",
                              "it is created on the first edit (hook) or the first repo-brain tool call", warn=True))
    try:
        with open(os.path.join(root, ".claude", "settings.json"), encoding="utf-8") as f:
            hooks = json.load(f).get("hooks", {})
        def runs(event, mode, every_tool=False):
            return any(re.search(rf"examples\.repo_brain\.hook {re.escape(mode)}(?![\w-])", h.get("command", ""))
                       and (not every_tool or e.get("matcher") == "*")
                       for e in hooks.get(event, []) for h in e.get("hooks", []))
        wanted = [("PreToolUse", "gate", True), ("PostToolUse", "observe", True),
                  ("PostToolUseFailure", "observe", True), ("SessionStart", "start", False),
                  ("SessionEnd", "end", False), ("UserPromptSubmit", "prompt", False), ("Stop", "stop", False)]
        missing = [f"{mode} on {event}" + (" for every tool" if every else "") for event, mode, every in wanted
                   if not runs(event, mode, every)]
        results.append(_check("hooks", not missing, "every tool call and the session go through the brain"
                              if not missing else f"missing: {', '.join(missing)}",
                              "restore the repo-brain hooks in .claude/settings.json"))
    except (OSError, ValueError) as error:
        results.append(_check("hooks", False, str(error), "restore .claude/settings.json"))
    try:
        with open(os.path.join(root, ".mcp.json"), encoding="utf-8") as f:
            server = json.load(f)["mcpServers"]["repo-brain"]
        results.append(_check("mcp server", "--brain" not in server.get("args", []),
                              " ".join([server.get("command", "")] + server.get("args", [])),
                              "drop --brain from repo-brain's args so it serves the shared brain"))
    except (OSError, ValueError, KeyError):
        results.append(_check("mcp server", False, "no repo-brain in .mcp.json", "restore .mcp.json"))
    approved = _approved(root)
    results.append(_check("mcp approved", approved is True,
                          {True: "Claude Code may start repo-brain", False: "not approved yet",
                           None: "unknown"}[approved],
                          "run `claude` in this folder and approve the project's repo-brain server (the agent then "
                          "gets the brain's tools; the hooks work without it)", warn=True))
    console = os.path.join(root, "apps", "console", "node_modules")
    results.append(_check("console", os.path.isdir(console), "dependencies installed" if os.path.isdir(console)
                          else "dependencies missing", "npm --prefix apps/console install", warn=True))
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m examples.repo_brain.doctor",
                                     description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--json", action="store_true", help="print the results as JSON")
    args = parser.parse_args(argv)
    results = diagnose(os.getcwd())
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        mark = {"ok": "ok  ", "warn": "WARN", "fail": "FAIL"}
        for r in results:
            print(f"{mark[r['status']]}  {r['check']:<16} {r['detail']}")
            if r["fix"]:
                print(f"      {'':<16} fix: {r['fix']}")
    return 1 if any(r["status"] == "fail" for r in results) else 0


if __name__ == "__main__":
    sys.exit(main())
