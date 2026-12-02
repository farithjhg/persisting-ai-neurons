"""Claude Code hooks that put every action through the repo brain, so an agent no longer has to remember to:

    python3 -m examples.repo_brain.hook gate    PreToolUse (every tool): classify, log, gate; runs pre / bash-pre
    python3 -m examples.repo_brain.hook observe PostToolUse and PostToolUseFailure (every tool): runs post / bash
    python3 -m examples.repo_brain.hook pre     PreToolUse  (Edit|Write|MultiEdit|NotebookEdit)
    python3 -m examples.repo_brain.hook post    PostToolUse (same tools): tells the agent its episode, once
    python3 -m examples.repo_brain.hook end     SessionEnd: closes the session's episode
    python3 -m examples.repo_brain.hook start   SessionStart: notes which files are already changed
    python3 -m examples.repo_brain.hook bash-pre PreToolUse (Bash): notes the files an area names, just before
    python3 -m examples.repo_brain.hook bash    PostToolUse (Bash): catches files a shell command changed
    python3 -m examples.repo_brain.hook prompt  UserPromptSubmit: recalls the lessons earlier sessions proved
    python3 -m examples.repo_brain.hook stop    Stop: once per session that did work, asks for a lesson to prove

``pre`` maps the edited file to its most specific area (``pack.json`` paths; a file in no area passes untouched),
opens one episode per Claude Code session on the first edit (kind ``session``, context ``{"session": <id>}``),
and commits the area there unless it already is. A vetoed commit blocks the edit (exit 2, the brain's reason on
stderr, which Claude Code shows the agent); ``constraint:human-only`` makes that true of the harness gate files in
every session.

**The gate** (``gate``, docs/ORCHESTRATOR_CONTRACT.md step 2) sees every tool call. It classifies it: a **read** (no
side effect outside the session: Read, Grep, Glob, a search, the task list) or an **act** (an edit, a command, a web
fetch, another MCP server's tool, a subagent, anything unknown), and the brain's own MCP tools as **brain**. Every call
is logged to ``<brain>/gate.jsonl`` with its class and the decision, and ``observe`` logs its result. Edits and
commands then go through ``pre`` and ``bash-pre`` as before. **It fails closed:** when an act needed the brain and
the brain could not answer (busy for 5 s, broken, a bad input), the act is refused with the reason (exit 2); a read
still runs and is logged ``unchecked``. A human who must work while the brain is down starts Claude Code with
``NEURONS_FAIL_OPEN=1``; an agent can't set its own hooks' environment. The modes ``pre``, ``bash-pre``, ``post`` and
``bash`` on their own keep their old behavior: what goes wrong never blocks.

A shell command (``sed``, a script, ``git checkout``) can change files the edit tools never see. After each Bash call
``bash`` compares ``git status`` with what it saw last (at session start, or the previous Bash call): every file the
command changed is committed to its area like an edit, and a changed file in a vetoed area is reported to the agent
(exit 2) with the brain's reason, to revert. The command has already run, so this catches rather than prevents.
``git status`` never shows a gitignored file, and the harness gate files (``.harness/active``, ``.approved``) are
gitignored, so ``bash-pre`` also notes every single file an area names just before each command, and ``bash``
compares those across that command only: a gate file a command creates is caught, and one the human creates between
two commands (``approve.sh`` in their own terminal) is not blamed on the next command.

Every brain call goes through the MCP server code with the brain's journal, so the hook's opens, commits and vetoes
show in the Brain Console's Interactions view like the agent's own. A small per-session state file in
``<brain>/sessions/`` remembers the episode and its committed areas, so an edit to an area already committed costs
no brain call.
"""

import json
import os
import re
import shlex
import subprocess
import sys
import time

from neurons.mcp import Journal, McpServer, SharedBackend

from .location import shared_brain
from .seed import load_pack, seed

TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")
SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
KIND = "session"
WAIT = 5.0  # seconds an edit waits for another session's brain call before it passes unchecked


def area_for(path, pack):
    """The most specific area whose ``paths`` cover ``path`` (relative, '/'-separated), or None. A path ending in '/'
    covers everything under it; any other names one file."""
    best, length = None, -1
    for fact in pack["facts"]:
        if fact["type"] != "area":
            continue
        for p in fact.get("props", {}).get("paths", []):
            covered = path.startswith(p) if p.endswith("/") else path == p
            if covered and len(p) > length:
                best, length = fact["id"], len(p)
    return best


class Brain:
    """The repo brain as the hook sees it: MCP tool calls on the shared brain, journaled with ``"source": "hook"``."""

    total = 0  # brain calls made in this process, for the trace

    def __init__(self, directory, source="hook", admin=False):
        self.directory = directory
        self.server = McpServer(SharedBackend(directory, "repo-brain", prepare=seed, wait=WAIT), enable_admin=admin,
                                journal=Journal(os.path.join(directory, "interactions.jsonl"), source=source))
        self.calls = 0

    def call(self, tool, arguments):
        """(ok, result or error) of one tool call."""
        self.calls += 1
        Brain.total += 1
        reply = self.server.handle_message({"jsonrpc": "2.0", "id": self.calls, "method": "tools/call",
                                            "params": {"name": tool, "arguments": arguments}})["result"]
        return not reply.get("isError"), reply.get("structuredContent") or {}


class State:
    """``<brain>/sessions/<session>.json``: the session's episode, its committed areas, whether the agent was told."""

    def __init__(self, directory, session):
        self.path = os.path.join(directory, "sessions", f"{session}.json")
        try:
            with open(self.path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            self.data = {}

    def save(self):
        os.makedirs(os.path.dirname(self.path), mode=0o700, exist_ok=True)
        tmp = self.path + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.data, f)
        os.replace(tmp, self.path)

    def remove(self):
        try:
            os.remove(self.path)
        except OSError:
            pass


def _episode(brain, state, session):
    """The session's open episode: the remembered one, an open one with this session's context, or a new one."""
    if state.data.get("episode"):
        return state.data["episode"]
    ok, found = brain.call("brain_list_episodes", {"status": "open", "kind": KIND, "props": {"session": session}})
    episodes = found.get("episodes", []) if ok else []
    if episodes:
        episode = episodes[-1]["id"]
        state.data.update(episode=episode, areas=sorted({c["item"] for c in episodes[-1].get("commitments", [])
                                                         if c.get("status") == "committed"}))
        return episode
    ok, opened = brain.call("brain_open_episode", {"kind": KIND, "context": {"session": session}})
    if not ok:
        raise RuntimeError(f"could not open an episode: {opened.get('error', opened)}")
    state.data.update(episode=opened["id"], areas=[], told=False)
    return opened["id"]


def pre(event, root, directory):
    """Exit status and stderr text for a PreToolUse event."""
    tool, session = event.get("tool_name"), event.get("session_id", "")
    args = event.get("tool_input") or {}
    target = args.get("file_path") or args.get("notebook_path")
    if tool not in TOOLS or not target or not SESSION_ID.fullmatch(session):
        return 0, ""
    target = os.path.realpath(os.path.join(root, target))
    root = toplevel(os.path.dirname(target)) or root  # the checkout the file is in: a worktree is its own root
    path = os.path.relpath(target, os.path.realpath(root))
    if path.startswith(".." + os.sep) or path == "..":
        return 0, ""  # outside the repository
    area = area_for(path.replace(os.sep, "/"), load_pack())
    if area is None:
        return 0, ""
    state = State(directory, session)
    if area in state.data.get("areas", []):
        return 0, ""
    episode, reason = _commit(Brain(directory), state, session, area)
    state.save()
    if reason is None:
        return 0, ""
    return 2, (f"Repo brain: {path} is in {area}, which is vetoed in episode {episode}: {reason}. Leave it "
               f"unchanged, or ask the user.")


def _commit(brain, state, session, area):
    """Commit ``area`` in the session's episode: (episode, None), or (episode, the veto's reason)."""
    result = {}
    for _ in range(2):  # a remembered episode closed since (by the agent, or a SessionEnd) is replaced once
        episode = _episode(brain, state, session)
        ok, result = brain.call("brain_commit", {"episode": episode, "item": area})
        if ok:
            state.data["areas"] = sorted(set(state.data.get("areas", [])) | {area})
            return episode, None
        if result.get("code") == "vetoed":
            return episode, result.get("reason", "")
        if result.get("code") != "episode_closed":
            break
        state.data = {k: v for k, v in state.data.items() if k == "seen"}
    raise RuntimeError(f"brain_commit of {area}: {result.get('code')}: {result.get('error', '')}")


def toplevel(path):
    """The top of the Git checkout (a worktree's own folder, not the main one) that holds ``path``, which may not exist
    yet; None outside Git."""
    while path and not os.path.isdir(path):
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent
    try:
        out = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=path, capture_output=True, text=True,
                             timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return os.path.realpath(out.stdout.strip()) if out.returncode == 0 and out.stdout.strip() else None


def changed_files(root):
    """{path: signature} of every file Git reports as changed or untracked (not ignored), signature = size and mtime,
    or None for a deleted file."""
    out = subprocess.run(["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"], cwd=root,
                         capture_output=True, check=True, timeout=30).stdout.decode("utf-8", "surrogateescape")
    entries, files = out.split("\0"), {}
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        status, path = entry[:2], entry[3:]
        if "R" in status or "C" in status:
            i += 1  # the rename's source follows
        files[path] = _signature(os.path.join(root, path))
    return files


def _signature(path):
    """[size, mtime] of a file, or None when there is none."""
    try:
        st = os.stat(path)
        return [st.st_size, st.st_mtime_ns]
    except OSError:
        return None


def named_files(root, pack):
    """{path: signature} of every single file an area names (a path not ending in '/'), whether Git shows it or not:
    the harness gate files are gitignored, so ``git status`` never sees a command create them."""
    return {p: _signature(os.path.join(root, p)) for fact in pack["facts"] if fact["type"] == "area"
            for p in fact.get("props", {}).get("paths", []) if not p.endswith("/")}


def bash_pre(event, root, directory):
    """PreToolUse Bash: the named files just before the command, so ``bash`` blames on it only what it changed (a gate
    file the human created between two commands is not the command's doing)."""
    session = event.get("session_id", "")
    if not SESSION_ID.fullmatch(session):
        return
    state = State(directory, session)
    state.data["named"] = named_files(root, load_pack())
    state.save()


HARVEST = ("Repo brain: your context was just summarized. Its errors and fixes are where lessons hide: for each one a "
           "later session needs, that no code search shows and that a command can prove, propose it now (one per "
           "call):\npython3 -m examples.repo_brain.learn propose --key <short-name> --text \"<one sentence>\" "
           "--check \"<shell command>\" --expect pass|fail|fail-on-head\nIt is kept only if the command does what "
           "you say; one already listed above needs no proposal.")
BRIEF_LEARNED = 3


def briefing(event, root, directory, state):
    """What the brain knows, for the agent's context at session start: the proven lessons, the strongest learned
    check rankings, this session's open episode on a resume, and, right after the context was summarized, a request
    to propose what the summary's errors and fixes taught. None when the brain has nothing to say."""
    from .learn import LESSONS_FILE, recall, recall_text, unproven
    parts = []
    committed = unproven(root, directory)
    if committed:
        lines = [f"- {text} [{key}" + (f", proven at {sha[:7]}" if sha else "") + "]" for key, text, sha in committed]
        parts.append(f"Repo lessons committed in {LESSONS_FILE} that this brain has not proved yet (CI keeps them true "
                     "on main; python3 -m examples.repo_brain.learn sync proves them here):\n" + "\n".join(lines))
    if not os.path.isdir(directory):
        return "\n\n".join(parts) or None
    from neurons import open_brain, store
    lessons = recall(directory, root)
    if lessons:
        parts.append(recall_text(lessons))
        state.data["recalled"] = sorted(key for key, _, _ in lessons)
    learned = [e for e in store.inspect(open_brain(directory, read_only=True))["learned"] if e["rel"] == "verified_by"]
    if learned:
        lines = [f"- {e['src']}: {e['dst']} {e['effective']:+.2f} ({e['evidence'].get('+', 0)} caught, "
                 f"{e['evidence'].get('-', 0)} missed)" for e in learned[:BRIEF_LEARNED]]
        parts.append("Repo brain, what past sessions taught it about which check verifies an area:\n" + "\n".join(lines))
    if state.data.get("episode"):
        areas = ", ".join(state.data.get("areas") or []) or "no area yet"
        parts.append(f"Repo brain: this session's episode {state.data['episode']} is still open (committed: {areas}).")
    if event.get("source") == "compact":
        parts.append(HARVEST)
    return "\n\n".join(parts) or None


def start(event, root, directory):
    """SessionStart: the baseline for the Bash hook's change detection, and the brain's briefing (or None)."""
    session = event.get("session_id", "")
    if not SESSION_ID.fullmatch(session):
        return None
    state = State(directory, session)
    state.data["seen"] = changed_files(root)
    context = briefing(event, root, directory, state)
    state.save()
    return context


def bash(event, root, directory):
    """Exit status and text for a PostToolUse Bash event: the areas of files the command changed are committed; a
    file in a vetoed area is reported to revert."""
    session = event.get("session_id", "")
    if not SESSION_ID.fullmatch(session):
        return 0, ""
    state = State(directory, session)
    pack = load_pack()
    state.data["commands"] = state.data.get("commands", 0) + 1
    _watch_check(event, state, pack, directory)
    before, now = state.data.get("seen"), changed_files(root)
    named_before, named_now = state.data.pop("named", None), named_files(root, pack)
    state.data["seen"] = now
    changed = set()
    if before is not None:  # without a baseline, nothing to compare with yet: from now on there is
        changed |= {path for path, signature in now.items() if before.get(path) != signature}
    if named_before is not None:  # files Git may not show, compared only across this command (bash-pre)
        changed |= {path for path, signature in named_now.items() if named_before.get(path) != signature}
    touched = {}
    for path in sorted(changed):
        area = area_for(path, pack)
        if area is not None and area not in state.data.get("areas", []):
            touched.setdefault(area, []).append(path)
    if not touched:
        state.save()
        return 0, ""
    brain, vetoed = Brain(directory), []
    for area, paths in sorted(touched.items()):
        episode, reason = _commit(brain, state, session, area)
        if reason is not None:
            vetoed.append(f"{', '.join(sorted(paths))} ({area}): {reason}")
    state.save()
    if not vetoed:
        return 0, ""
    return 2, ("Repo brain: that command changed files in vetoed areas. Revert them (git checkout -- <file>, or "
               "delete a new file) unless the user asked for it: " + "; ".join(vetoed))


OPERATORS = {"&&", "||", ";", "|", "&", "|&", ";;"}
REDIRECTS = {">", ">>", "<", ">&", "&>", "<&", ">|", "&>>"}
VERBOSITY = {"-v", "-q", "--verbose", "--quiet", "-b", "--buffer"}
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def _segments(command):
    """[(operator before it, [words])] of a shell command, with env assignments and redirections removed; None when it
    can't be parsed (unbalanced quotes) or uses substitution, so it is never taken for a check."""
    if "`" in command or "$(" in command:
        return None
    lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return None
    segments, words, before, skip = [], [], None, False
    for token in tokens:
        if skip:
            skip = False
        elif token in OPERATORS:
            segments.append((before, words))
            words, before = [], token
        elif token in REDIRECTS:
            if words and words[-1].isdigit():
                words.pop()  # the fd of 2>file
            skip = True  # the redirection's target
        elif not words and ASSIGNMENT.match(token):
            continue  # PATH=... before the command
        else:
            words.append(token)
    segments.append((before, words))
    return [(op, w) for op, w in segments if w or op is None]


def check_in(command, pack):
    """The pack check that ``command`` runs so that the command's exit status is the check's, or None.

    The check must be the last thing the command runs (no ``| tail``, which reports tail's status, nor ``; x`` or
    ``|| x``), may follow only ``cd <dir> &&``, and must be the check's own command: optionally with -v/-q, with its
    output redirected, or after ``PATH=...``. A narrower run (``-p test_x.py``) is another command, and a command that
    merely mentions the check (``learn propose --check "..."``) runs something else."""
    segments = _segments(command)
    if not segments:
        return None
    *prefix, (before, words) = segments
    if prefix and before != "&&":
        return None
    for i, (op, prior) in enumerate(prefix):
        if prior[:1] != ["cd"] or len(prior) > 2 or (i and op != "&&"):
            return None
    for fact in pack["facts"]:
        own = (fact.get("props") or {}).get("command")
        if fact["type"] != "check" or not own:
            continue
        expected = shlex.split(own)
        if words[:len(expected)] == expected and set(words[len(expected):]) <= VERBOSITY:
            return fact["id"]
    return None


def _watch_check(event, state, pack, directory):
    """Settle the session's pending suggestion from check commands the agent ran itself, by their exit status alone
    (a failed command arrives as ``PostToolUseFailure``). A check that goes red and later green in this session caught
    something and the agent fixed it: if it is the suggested check, the suggestion is ``accepted``; if the suggested
    check had already run green, it missed what this one caught, so ``rejected``. A check that stays red, or only ever
    ran green, settles nothing (a failure that is never fixed may be one HEAD already has). Returns the outcome
    settled, or None."""
    command = (event.get("tool_input") or {}).get("command") or ""
    check = check_in(command, pack)
    if check is None:
        return None
    red = event.get("hook_event_name") == "PostToolUseFailure"
    runs = state.data.setdefault("runs", {})
    history = runs.setdefault(check, [])
    history.append("red" if red else "green")
    del history[:-20]
    pending = state.data.get("suggestion")
    caught = not red and "red" in history[:-1]
    if not caught or not pending or pending.get("settled") or not state.data.get("episode"):
        return None
    winner = pending["winner"]
    if check == winner:
        outcome = "accepted"
    elif "green" in runs.get(winner, []) and "red" not in runs.get(winner, []):
        outcome = "rejected"
    else:
        return None
    ok, _ = Brain(directory).call("brain_settle", {"episode": state.data["episode"], "suggestion": pending["id"],
                                                   "outcome": outcome})
    pending["settled"] = outcome if ok else "failed"
    return outcome if ok else None


def checks_for(area, pack):
    """The area's checks as ``brain_suggest`` candidates, with the pack's ``verified_by`` priors."""
    return [{"item": syn["dst"], "prior": syn.get("weight", 0.0)} for syn in pack["synapses"]
            if syn["src"] == area and syn["rel"] == "verified_by"]


def _suggest(brain, episode, area):
    """The brain's check ranking for ``area`` (prior + learned) as one line for the agent, and the pending suggestion
    ``{"id", "for", "winner"}``; ``(None, None)`` when there is nothing to rank."""
    candidates = checks_for(area, load_pack())
    if not candidates:
        return None, None
    ok, found = brain.call("brain_suggest", {"episode": episode, "need": "checks", "for": area,
                                             "candidates": candidates})
    if not ok or not found.get("suggestion"):
        return None, None
    winner = found["winner"]["item"] if isinstance(found.get("winner"), dict) else found.get("winner")
    ranked = ", ".join(f"{r['item']} ({r['score']:+.2f})" for r in found.get("ranked", []))
    return (f"For {area} the brain ranks the checks: {ranked}. Before you finish, run the first with "
            f"python3 -m examples.repo_brain.checks run --check {winner} --suggestion {found['suggestion']} "
            f"(it is judged against HEAD and teaches the brain); run another too if you doubt it. Running a "
            f"check's own command teaches it too: a check that goes red and then green in this session caught "
            f"something."), {"id": found["suggestion"], "for": area, "winner": winner}


def post(event, directory):
    """Context for the agent, once per session: its episode, and the brain's check ranking for the first area."""
    session = event.get("session_id", "")
    if not SESSION_ID.fullmatch(session):
        return None
    state = State(directory, session)
    if not state.data.get("episode") or state.data.get("told"):
        return None
    state.data["told"] = True
    state.save()
    episode = state.data["episode"]
    areas = state.data.get("areas") or []
    checks, pending = _suggest(Brain(directory), episode, areas[0]) if areas else (None, None)
    if pending:
        state.data["suggestion"] = pending
        state.save()
    return (f"Repo brain: this session's episode is {episode}, opened by the edit hook. Each edit commits its area "
            f"there and an edit to a vetoed area is refused. To protect an area, brain_record kind must_not_change "
            f"with its scope: mention on {episode}. "
            + (checks or f"Before verifying, brain_suggest (need checks, for the area) and run the winner with "
                         f"python3 -m examples.repo_brain.checks run --check <it> --suggestion <id>, which settles "
                         f"it from what the run shows.")
            + " The episode closes when the session ends.")


LEARN_AFTER_COMMANDS = 3  # a session that ran this many shell commands, or edited a file, did work worth a lesson
LEARN = ("Repo brain: before you finish, did this session find something a later session should know that no code "
         "search shows, and that a command can prove? A test already broken on HEAD, the command that really verifies "
         "an area, a trap in this machine's setup. If so, propose it (one lesson per call):\n"
         "python3 -m examples.repo_brain.learn propose --key <short-name> --text \"<one sentence>\" "
         "--check \"<shell command>\" --expect pass|fail|fail-on-head\n"
         "It is kept only if the command does what you say. Nothing worth keeping? Then just finish; you are asked "
         "once per session.")


def prompt(event, root, directory):
    """Context for a UserPromptSubmit: the proven lessons, on a session's first prompt and when new ones appear."""
    session = event.get("session_id", "")
    if not SESSION_ID.fullmatch(session):
        return None
    from .learn import recall, recall_text
    lessons = recall(directory, root)
    state = State(directory, session)
    told = sorted(key for key, _, _ in lessons)
    if not lessons or state.data.get("recalled") == told:
        return None
    state.data["recalled"] = told
    state.save()
    return recall_text(lessons)


def stop(event, directory):
    """The reason to block a Stop once, asking for a lesson; None to let it stop."""
    session = event.get("session_id", "")
    if not SESSION_ID.fullmatch(session) or event.get("stop_hook_active"):
        return None
    state = State(directory, session)
    worked = state.data.get("areas") or state.data.get("commands", 0) >= LEARN_AFTER_COMMANDS
    if not worked or state.data.get("asked_to_learn"):
        return None
    state.data["asked_to_learn"] = True
    state.save()
    return LEARN


def end(event, directory):
    session = event.get("session_id", "")
    if not SESSION_ID.fullmatch(session):
        return
    state = State(directory, session)
    episode = state.data.get("episode")
    if episode:
        Brain(directory).call("brain_close_episode", {"episode": episode, "outcome": "ended"})
    state.remove()


READ_TOOLS = frozenset({"Read", "Glob", "Grep", "LS", "NotebookRead", "WebSearch", "ToolSearch", "TodoWrite", "TodoRead",
                        "TaskCreate", "TaskUpdate", "TaskGet", "TaskList", "AskUserQuestion", "EnterPlanMode",
                        "ExitPlanMode", "ListMcpResourcesTool", "ReadMcpResourceTool"})
BRAIN_TOOL_PREFIX = "mcp__repo-brain__"
FAIL_OPEN = "NEURONS_FAIL_OPEN"
GATE_LOG = "gate.jsonl"


def classify(tool):
    """``read`` (no side effect outside the session), ``brain`` (the brain's own MCP tools, journaled by the brain) or
    ``act`` (everything else, an unknown tool included: a side effect is assumed until shown otherwise)."""
    if tool in READ_TOOLS:
        return "read"
    if tool.startswith(BRAIN_TOOL_PREFIX):
        return "brain"
    return "act"


def _target(event):
    args = event.get("tool_input") or {}
    for key in ("file_path", "notebook_path", "path", "url", "pattern", "query"):
        if isinstance(args.get(key), str):
            return args[key][:300]
    command = args.get("command")
    return command[:300] if isinstance(command, str) else None


def _gate_log(directory, row):
    """One JSON line per gate decision or result in ``<brain>/gate.jsonl`` (O_APPEND, so sessions can share it)."""
    try:
        os.makedirs(directory, mode=0o700, exist_ok=True)
        fd = os.open(os.path.join(directory, GATE_LOG), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (json.dumps(row) + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    except OSError as error:
        print(f"repo-brain gate: could not log ({error})", file=sys.stderr)


def _refused(tool, error):
    return (f"Repo brain could not check this {tool} call ({type(error).__name__}: {error}), so it is refused: the "
            f"gate fails closed. Retry shortly. If the brain stays down, a human can start Claude Code with "
            f"{FAIL_OPEN}=1 to let actions through unchecked.")


def gate(event, root, directory):
    """PreToolUse for every tool: (exit status, message). See the module docstring."""
    tool = event.get("tool_name") or ""
    kind = classify(tool)
    try:
        if tool in TOOLS:
            status, message = pre(event, root, directory)
        elif tool == "Bash":
            bash_pre(event, root, directory)
            status, message = 0, ""
        else:
            status, message = 0, ""
        decision = "veto" if status == 2 else "allow"
    except Exception as error:
        if kind == "act" and not os.environ.get(FAIL_OPEN):
            status, message, decision = 2, _refused(tool, error), "refused"
        else:
            status, message, decision = 0, f"repo-brain gate: {type(error).__name__}: {error}; the {tool} call runs unchecked", "unchecked"
    _gate_log(directory, {"ts": round(time.time(), 3), "phase": "gate", "session": event.get("session_id"),
                          "tool": tool, "class": kind, "target": _target(event), "decision": decision})
    return status, message


def observe(event, root, directory):
    """PostToolUse / PostToolUseFailure for every tool: (exit status, message, additional context or None)."""
    tool = event.get("tool_name") or ""
    failed = event.get("hook_event_name") == "PostToolUseFailure"
    _gate_log(directory, {"ts": round(time.time(), 3), "phase": "result", "session": event.get("session_id"),
                          "tool": tool, "class": classify(tool), "ok": not failed})
    if tool == "Bash":
        status, message = bash(event, root, directory)
        return status, message, None
    if tool in TOOLS and not failed and os.path.isdir(directory):
        return 0, "", post(event, directory)
    return 0, "", None


TRACE = "NEURONS_HOOK_TRACE"


def _trace(mode, event, status, started):
    """With ``NEURONS_HOOK_TRACE`` set to a file, one JSON line per hook run: when, which mode and session, the exit
    status and how many brain calls it made. For evaluations (``evals/ab``): proof that the hooks fired."""
    path = os.environ.get(TRACE)
    if not path:
        return
    line = json.dumps({"ts": round(started, 3), "mode": mode, "session": event.get("session_id"),
                       "tool": event.get("tool_name"), "status": status, "brain_calls": Brain.total,
                       "ms": round((time.time() - started) * 1000, 1)})
    try:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (line + "\n").encode("utf-8"))
        finally:
            os.close(fd)
    except OSError:
        pass  # a trace never changes what the hook does


def _trace_mode(mode, event):
    """The mode a trace line names: ``gate`` and ``observe`` report the edit or command step they ran (``pre``,
    ``bash-pre``, ``post``, ``bash``), so evaluations that look for those still see them."""
    tool = event.get("tool_name") if isinstance(event, dict) else None
    if mode == "gate":
        return "pre" if tool in TOOLS else "bash-pre" if tool == "Bash" else "gate"
    if mode == "observe":
        return "post" if tool in TOOLS else "bash" if tool == "Bash" else "observe"
    return mode


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    mode = argv[0] if argv else ""
    started, event, status = time.time(), {}, 0
    try:
        event = json.load(sys.stdin)
        status = _dispatch(mode, event)
    except Exception as error:
        if mode == "gate" and not os.environ.get(FAIL_OPEN):  # an unreadable call can't be shown to be a read
            print(_refused("tool", error), file=sys.stderr)
            status = 2
        else:  # every other mode never blocks on the hook's own failure
            print(f"repo-brain hook ({mode}): {type(error).__name__}: {error}; the edit is not checked", file=sys.stderr)
    _trace(_trace_mode(mode, event), event if isinstance(event, dict) else {}, status, started)
    return status


def _dispatch(mode, event):
    # The session's own checkout: CLAUDE_PROJECT_DIR is the main one even when the session works in a worktree inside
    # it, where every path would then fall outside the pack's areas and pass unseen.
    project = os.environ.get("CLAUDE_PROJECT_DIR")
    root = toplevel(event.get("cwd") or "") or project or event.get("cwd") or os.getcwd()
    directory = shared_brain(root)
    if mode == "gate":
        status, message = gate(event, root, directory)
        if message:
            print(message, file=sys.stderr)
        return status
    if mode == "observe":
        status, message, context = observe(event, root, directory)
        if message:
            print(message, file=sys.stderr)
        if context:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}}))
        return status
    if mode in ("pre", "bash"):
        status, message = (pre if mode == "pre" else bash)(event, root, directory)
        if message:
            print(message, file=sys.stderr)
        return status
    if mode == "start":
        context = start(event, root, directory)
        if context:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": context}}))
        return 0
    if mode == "bash-pre":
        bash_pre(event, root, directory)
        return 0
    if not os.path.isdir(directory):
        return 0
    if mode == "post":
        context = post(event, directory)
        if context:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": context}}))
        return 0
    if mode == "end":
        end(event, directory)
        return 0
    if mode == "prompt":
        context = prompt(event, root, directory)
        if context:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context}}))
        return 0
    if mode == "stop":
        reason = stop(event, directory)
        if reason:
            print(json.dumps({"decision": "block", "reason": reason}))
        return 0
    print(f"repo-brain hook: unknown mode {mode!r} (gate, observe, pre, post, end, start, bash-pre, bash, prompt or "
          "stop)",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
