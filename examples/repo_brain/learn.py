"""What a session learned, kept only if a command proves it: propose, confirm, recall.

    python3 -m examples.repo_brain.learn propose --key KEY --text TEXT --check CMD --expect pass|fail|fail-on-head
    python3 -m examples.repo_brain.learn list [--json]
    python3 -m examples.repo_brain.learn recheck [--json]
    python3 -m examples.repo_brain.learn verify [--json]     re-prove lessons.jsonl with no brain (CI)
    python3 -m examples.repo_brain.learn sync                prove lessons.jsonl into this brain

**The repository keeps the lessons.** A published lesson is written to ``lessons.jsonl`` at the repository root (one
JSON object per line, sorted by key: key, text, check, expect, proven_at), to be reviewed and committed like code; a
revoked one is removed from it. The brain lives in the Git directory and a fresh clone or cloud session starts without
one, so the file is what carries lessons between machines and people. Nothing in the file is served as proven: the
session briefing names committed lessons this brain has not proved yet as such, ``sync`` proves them through the same
gate as a proposal, and CI (``.github/workflows/lessons.yml``) runs ``verify`` on every push so a lesson that stopped
being true fails the build.

A session finds things a later one would want and that no code search shows: a test already broken on ``HEAD``, the
command that really verifies an area, a trap in this machine's setup. The model may **propose** such a lesson, with a
shell command that proves it and what the command should do:

- ``pass``: it exits 0 here (e.g. "the console tests verify the hygiene report: npm --prefix apps/console test");
- ``fail``: it fails here (e.g. "python3 is the system 3.9 in hook shells: python3 -c 'import sys; assert
  sys.version_info >= (3, 10)'");
- ``fail-on-head``: it fails on a clean checkout of ``HEAD`` (e.g. "server.test_x is broken on HEAD: a dependency is
  missing"), run in a temporary ``git worktree``, never in the working tree.

The proposal is observed as a knowledge **candidate** (``brain_observe_knowledge``): never served as it is. Then this
code, not the model, runs the command: only if it does what the lesson says is the candidate **published**
(``brain_publish_knowledge``, valid ``VALID_DAYS``), superseding an earlier lesson with the same key. A lesson whose
command doesn't reproduce stays a candidate, and the proposer is told why.

**Recheck** (``recheck``) re-runs the check of every *stale* lesson, as ``neurons.hygiene`` finds them: proven at a
commit other than ``HEAD``, or expiring within a week. A check that still holds publishes the lesson again at ``HEAD``
(superseding the old one); one that no longer holds revokes it (``brain_revoke_knowledge``, admin, called by this code
only), so a session is never told what is no longer true.

**Recall** (``recall``, used by the ``prompt`` hook) reads the published lessons on the first prompt of each session and
whenever one was published since: each lesson through ``brain_resolve_knowledge``, so a key whose lessons disagree is
not served. A lesson confirmed at another commit says so. Lessons live in the shared repo brain under the subject
``repo``; nothing is sent anywhere.
"""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

from neurons.store import open_brain

from .checks import head, link_installed
from .hook import Brain
from .location import shared_brain

SUBJECT = "repo"
VALID_DAYS = 30
EXPECT = ("pass", "fail", "fail-on-head")
KEY = re.compile(r"[a-z0-9][a-z0-9:._-]{2,79}")
TIMEOUT = 900
DAY = 86400.0
LESSONS_FILE = "lessons.jsonl"
FIELDS = ("key", "text", "check", "expect", "proven_at")


def read_file(root):
    """The lessons committed in ``lessons.jsonl`` at ``root``, by key (none when there is no file). A line that is not
    a lesson is an error: the file is reviewed like code and a bad line should fail loudly, not be skipped."""
    path = os.path.join(root, LESSONS_FILE)
    if not os.path.exists(path):
        return {}
    lessons = {}
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            if not line.strip():
                continue
            entry = json.loads(line)
            if not isinstance(entry, dict) or not KEY.fullmatch(str(entry.get("key", ""))) \
                    or entry.get("expect") not in EXPECT or not entry.get("check") or not entry.get("text"):
                raise ValueError(f"{LESSONS_FILE}:{number}: not a lesson (key, text, check, expect)")
            lessons[entry["key"]] = {field: entry.get(field) for field in FIELDS}
    return lessons


def write_file(root, lessons):
    """Write ``lessons`` (by key) to ``lessons.jsonl``, one per line sorted by key so a diff shows exactly what changed;
    an empty set removes the file."""
    path = os.path.join(root, LESSONS_FILE)
    if not lessons:
        if os.path.exists(path):
            os.remove(path)
        return
    lines = [json.dumps({field: lessons[key][field] for field in FIELDS}, ensure_ascii=False) for key in sorted(lessons)]
    with open(path + ".tmp", "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")
    os.replace(path + ".tmp", path)


def _file_put(root, key, text, check, expect, sha):
    lessons = read_file(root)
    lessons[key] = {"key": key, "text": text.strip(), "check": check, "expect": expect, "proven_at": sha}
    write_file(root, lessons)


def _file_drop(root, key):
    lessons = read_file(root)
    if lessons.pop(key, None) is not None:
        write_file(root, lessons)
        return True
    return False


def _run(command, cwd):
    try:
        proc = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return None, f"timed out after {TIMEOUT}s"
    tail = (proc.stdout + proc.stderr).strip().splitlines()[-1:] or [""]
    return proc.returncode, tail[0][:200]


def confirm(check, expect, root):
    """Whether ``check`` does what ``expect`` says, and a one-line account of the run."""
    if expect == "fail-on-head":
        temp = tempfile.mkdtemp(prefix="repo-brain-learn-")
        tree = os.path.join(temp, "head")
        try:
            subprocess.run(["git", "worktree", "add", "--detach", "-q", tree, head(root)], cwd=root, check=True,
                           capture_output=True)
            link_installed(root, tree)
            status, tail = _run(check, tree)
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", tree], cwd=root, capture_output=True)
            shutil.rmtree(temp, ignore_errors=True)
        where = "on a clean checkout of HEAD"
    else:
        status, tail = _run(check, root)
        where = "here"
    if status is None:
        return False, f"{where}: {tail}"
    held = status == 0 if expect == "pass" else status != 0
    return held, f"{where}: exit {status}" + (f" ({tail})" if tail else "")


def _published(graph):
    """Published, unexpired lessons by key, read without the brain's lock."""
    from neurons.knowledge import KnowledgeBrain
    state = KnowledgeBrain(graph)._state()
    now = graph.clock()
    return {item["event"]["claim"]["key"]: item for item in state["items"].values()
            if item["subject"] == SUBJECT and item["state"] == "published"
            and now < item["approval"]["valid_until"]}


def propose(key, text, check, expect, root, directory, brain=None, proof=None, record=True):
    """Observe the lesson as a candidate, run its check, publish it if the check holds, and (``record``) write it to
    ``lessons.jsonl`` for review. Returns a report. ``proof``, a ``confirm`` result for this ``HEAD``, spares running
    the check again."""
    if not KEY.fullmatch(key):
        raise ValueError("key: 3 to 80 of a-z 0-9 : . _ -, starting with a letter or digit")
    if not text.strip() or len(text) > 300:
        raise ValueError("text: 1 to 300 characters")
    if expect not in EXPECT:
        raise ValueError(f"expect: one of {', '.join(EXPECT)}")
    brain = brain or Brain(directory, source="learn", admin=True)
    sha = head(root)
    observed = time.time() - 1
    value = {"text": text.strip(), "check": check, "expect": expect}
    event_id = hashlib.sha256(json.dumps([key, value, sha, observed]).encode()).hexdigest()[:32]
    event = {"event_id": event_id, "source": {"id": "claude-code", "revision": sha}, "observed_at": observed,
             "claim": {"key": key, "kind": "fact", "value": value}}
    ok, candidate = brain.call("brain_observe_knowledge", {"event": event, "subject": SUBJECT})
    if not ok:
        raise ValueError(f"the brain refused the proposal: {candidate.get('code')}")
    held, account = proof or confirm(check, expect, root)
    report = {"key": key, "id": candidate["id"], "confirmed": held, "run": account, "published": False}
    if not held:
        report["why"] = f"the check did not {expect.replace('-', ' ')} {account}; the lesson stays a candidate"
        return report
    previous = []
    if os.path.isdir(directory):
        graph = open_brain(directory, read_only=True)
        old = _published(graph).get(key)
        previous = [old["id"]] if old and old["scope"] == "subject" else []
    ok, published = brain.call("brain_publish_knowledge", {"id": candidate["id"], "valid_until": time.time() + VALID_DAYS * DAY,
                                                           "supersedes": previous})
    report["published"] = ok
    if not ok:
        report["why"] = f"publish refused: {published.get('code')}"
    elif record:
        _file_put(root, key, text, check, expect, sha)
        report["file"] = LESSONS_FILE
    return report


def recheck(root, directory, brain=None):
    """Prove every stale lesson again at ``HEAD``: publish it again if its check holds, revoke it if not. Returns one
    report per lesson rechecked: ``{"key", "id", "stale", "confirmed", "run", "action": "republished"|"revoked"|
    "refused", ...}``."""
    if not os.path.isdir(directory):
        return []
    from neurons import hygiene
    sha = head(root)
    graph = open_brain(directory, read_only=True)
    stale = [lesson for lesson in hygiene.report(graph, head=sha)["lessons"] if lesson["stale"]]
    reports = []
    for lesson in stale:
        report = {"key": lesson["key"], "id": lesson["id"], "stale": lesson["stale"]}
        if lesson["expect"] not in EXPECT or not lesson["check"]:
            report.update(confirmed=False, run="no check to run")
            held, account = False, report["run"]
        else:
            held, account = confirm(lesson["check"], lesson["expect"], root)
            report.update(confirmed=held, run=account)
        brain = brain or Brain(directory, source="learn", admin=True)
        if held:
            published = propose(lesson["key"], lesson["text"], lesson["check"], lesson["expect"], root, directory,
                                brain=brain, proof=(held, account))
            report.update(action="republished" if published["published"] else "refused", new_id=published["id"])
            if not published["published"]:
                report["why"] = published.get("why")
        else:
            ok, result = brain.call("brain_revoke_knowledge", {"id": lesson["id"]})
            report["action"] = "revoked" if ok else "refused"
            if not ok:
                report["why"] = f"revoke refused: {result.get('code')}"
            elif _file_drop(root, lesson["key"]):
                report["file"] = f"removed from {LESSONS_FILE}"
        reports.append(report)
    return reports


def verify(root):
    """Run the check of every lesson in ``lessons.jsonl``, here and at ``HEAD`` as it says, with no brain: what CI runs
    so a lesson that stopped being true fails the build instead of misleading the next session. One report each."""
    reports = []
    for key, lesson in sorted(read_file(root).items()):
        held, account = confirm(lesson["check"], lesson["expect"], root)
        reports.append({"key": key, "held": held, "run": account})
    return reports


def sync(root, directory, brain=None):
    """Prove the lessons in ``lessons.jsonl`` that this brain doesn't hold (a fresh clone, a cloud session) and publish
    them: through the same gate as a proposal, so a line in the file is never served unproven by the brain. Returns
    one report per lesson proved; a lesson already published with the same text, check and expect is skipped."""
    held = {}
    if os.path.isdir(directory):
        for key, item in _published(open_brain(directory, read_only=True)).items():
            value = item["event"]["claim"]["value"]
            held[key] = (value.get("text"), value.get("check"), value.get("expect"))
    reports = []
    for key, lesson in sorted(read_file(root).items()):
        if held.get(key) == (lesson["text"], lesson["check"], lesson["expect"]):
            continue
        brain = brain or Brain(directory, source="learn", admin=True)
        reports.append(propose(key, lesson["text"], lesson["check"], lesson["expect"], root, directory, brain=brain,
                               record=False))
    return reports


def unproven(root, directory):
    """``[(key, text, proven_at)]`` of the committed lessons this brain does not publish yet: told to a session as what
    the repository says, not what this brain proved."""
    try:
        committed = read_file(root)
    except (ValueError, OSError):
        return []
    published = set()
    if os.path.isdir(directory):
        published = set(_published(open_brain(directory, read_only=True)))
    return [(key, lesson["text"], lesson.get("proven_at") or "") for key, lesson in sorted(committed.items())
            if key not in published]


def recall(directory, root=None):
    """The lessons to tell a session: ``[(key, text, note)]``, each resolved by the knowledge core."""
    if not os.path.isdir(directory):
        return []
    from neurons.knowledge import KnowledgeBrain
    graph = open_brain(directory, read_only=True)
    knowledge, sha = KnowledgeBrain(graph), None
    if root:
        try:
            sha = head(root)
        except (subprocess.SubprocessError, OSError):
            sha = None
    out = []
    for key, item in sorted(_published(graph).items()):
        resolved = knowledge.resolve({"key": key}, subject=SUBJECT)
        if resolved["decision"] != "answer":
            continue
        value, revision = resolved["answer"], item["event"]["source"]["revision"]
        note = "" if sha in (None, revision) else f"confirmed at {revision[:7]}; HEAD has moved since"
        out.append((key, value["text"], note))
    return out


def recall_text(lessons):
    lines = [f"- {text}" + (f" ({note})" if note else "") + f" [{key}]" for key, text, note in lessons]
    return ("Repo brain, lessons confirmed by a command in earlier sessions:\n" + "\n".join(lines)) if lines else ""


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m examples.repo_brain.learn",
                                     description=(__doc__ or "").split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("propose", help="propose a lesson; it is published only if its check holds")
    cmd.add_argument("--key", required=True, help="a short stable name, e.g. known-failure:server.test_mcp")
    cmd.add_argument("--text", required=True, help="the lesson, one sentence a later session can act on")
    cmd.add_argument("--check", required=True, help="the shell command that proves it")
    cmd.add_argument("--expect", required=True, choices=EXPECT)
    listing = sub.add_parser("list", help="the lessons a session is told")
    listing.add_argument("--json", action="store_true")
    again = sub.add_parser("recheck", help="re-run the check of every stale lesson: publish it again or revoke it")
    again.add_argument("--json", action="store_true")
    check = sub.add_parser("verify", help=f"run every check in {LESSONS_FILE} (no brain; what CI runs)")
    check.add_argument("--json", action="store_true")
    sub.add_parser("sync", help=f"prove the lessons in {LESSONS_FILE} this brain doesn't hold yet, and publish them")
    args = parser.parse_args(argv)
    root = os.getcwd()
    if args.command == "verify":
        try:
            reports = verify(root)
        except (ValueError, subprocess.SubprocessError, OSError) as error:
            print(f"verify failed: {error}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(reports, indent=2))
        else:
            for r in reports:
                print(f"{'holds' if r['held'] else 'STALE':<6} {r['key']}: {r['run']}")
            stale = [r["key"] for r in reports if not r["held"]]
            print(f"{len(reports)} lesson(s) checked" + (f"; {len(stale)} no longer hold: remove or fix them in "
                  f"{LESSONS_FILE} (python3 -m examples.repo_brain.learn recheck does it for a local brain)"
                  if stale else ""))
        return 0 if all(r["held"] for r in reports) else 1
    directory = shared_brain(root)
    if args.command == "sync":
        try:
            reports = sync(root, directory)
        except (ValueError, subprocess.SubprocessError, OSError) as error:
            print(f"sync failed: {error}", file=sys.stderr)
            return 2
        for r in reports:
            print(f"{'published' if r['published'] else 'NOT kept':<9} {r['key']}: {r['run']}"
                  + (f"; {r['why']}" if r.get("why") else ""))
        print(f"{len(reports)} lesson(s) proved" if reports else "the brain already holds every committed lesson")
        return 0 if all(r["published"] for r in reports) else 1
    if args.command == "list":
        lessons = recall(directory, root)
        print(json.dumps(lessons, indent=2) if args.json else (recall_text(lessons) or "no lessons yet"))
        return 0
    if args.command == "recheck":
        try:
            reports = recheck(root, directory)
        except (ValueError, subprocess.SubprocessError, OSError) as error:
            print(f"recheck failed: {error}", file=sys.stderr)
            return 2
        if args.json:
            print(json.dumps(reports, indent=2))
        else:
            for r in reports:
                print(f"{r['action']:<11} {r['key']} ({', '.join(r['stale'])}): {r['run']}"
                      + (f"; {r['why']}" if r.get("why") else ""))
            print(f"{len(reports)} stale lesson(s) rechecked" if reports else "no stale lessons")
        return 0 if all(r["action"] != "refused" for r in reports) else 1
    try:
        report = propose(args.key, args.text, args.check, args.expect, root, directory)
    except (ValueError, subprocess.SubprocessError, OSError) as error:
        print(f"proposal refused: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["published"] else 1


if __name__ == "__main__":
    sys.exit(main())
