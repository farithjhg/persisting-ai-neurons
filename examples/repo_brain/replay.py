"""Replay before promoting: what would a change to ``pack.json`` have changed in the sessions the brain already saw?

    python3 -m examples.repo_brain.replay [--base HEAD] [--pack examples/repo_brain/pack.json]
                                          [--journal <brain>/interactions.jsonl] [--fail-on-change] [--json]

A pack change (a new constraint, a moved prior, a new check) changes what the brain will veto and suggest from now
on. Before it is promoted, the brain's journal is replayed twice, in two fresh in-memory brains: one seeded with the
pack at ``--base`` (by default the one committed at ``HEAD``), one with the candidate ``--pack`` (by default the working
copy). Every episode call is sent to both, in the journal's order and at the journal's time, so learned weights build
up and decay as they did. Then the two are compared call by call:

- a **commit** vetoed by one pack and allowed by the other (an edit the hook would now block, or now let through);
- a **suggestion** whose winner differs (a session would now be told to run another check).

Settles are replayed only where the winner is the same as recorded: an outcome observed for one check says nothing
about another, so a changed winner's suggestion lapses in the replay, as it would have. Suggestions the hook or the
primer made (``source`` ``hook`` or ``prime``) take their candidates from each pack, as the hook does; the agent's own
take the candidates it sent.

A journal may start in the middle of a brain's history (an episode opened before it was kept): such an episode is
opened in the replay when first named, and the base replay's disagreements with what was recorded are counted as
``unreproduced``, so a reader can tell a pack's effect from the journal's gaps. Nothing is written but the report.
Exit status 1 with ``--fail-on-change`` when the candidate changes any outcome (a CI gate), else 0.
"""

import argparse
import json
import os
import subprocess
import sys

from neurons.graph import Graph
from neurons.mcp import LocalBackend, McpServer

from .hook import checks_for
from .location import shared_brain
from .seed import PACK_FILE, seed

REPLAYED = ("brain_open_episode", "brain_record", "brain_commit", "brain_withdraw", "brain_suggest", "brain_settle",
            "brain_advance_episode", "brain_close_episode")
GENERATED = ("hook", "prime")  # suggestions whose candidates come from the pack


def pack_at(ref, root):
    """The pack as committed at ``ref``."""
    rel = os.path.relpath(PACK_FILE, root).replace(os.sep, "/")
    shown = subprocess.run(["git", "show", f"{ref}:{rel}"], cwd=root, capture_output=True, text=True)
    if shown.returncode != 0:
        raise ValueError(f"no {rel} at {ref}: {shown.stderr.strip()}")
    return json.loads(shown.stdout)


def read_journal(path):
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("tool") in REPLAYED and isinstance(row.get("args"), dict):
                rows.append(row)
    return rows


class Side:
    """One replay: a fresh brain seeded with ``pack``, and the map from recorded ids to its own."""

    def __init__(self, pack):
        self.now = 0.0
        self.graph = Graph(clock=lambda: self.now)
        seed(self.graph, pack)
        self.pack = pack
        self.server = McpServer(LocalBackend(self.graph, name="replay"))
        self.ids = {}  # recorded episode id -> replayed
        self.calls = 0

    def call(self, tool, args):
        self.calls += 1
        reply = self.server.handle_message({"jsonrpc": "2.0", "id": self.calls, "method": "tools/call",
                                            "params": {"name": tool, "arguments": args}})["result"]
        return not reply.get("isError"), reply.get("structuredContent") or {}

    def episode(self, recorded):
        """The replayed id of a recorded episode, opening it here if the journal never showed it open."""
        if recorded not in self.ids:
            kind = recorded.rsplit(":", 1)[0] if ":" in recorded else "session"
            ok, opened = self.call("brain_open_episode", {"kind": kind, "context": {"replayed": recorded}})
            self.ids[recorded] = opened["id"] if ok else None
        return self.ids[recorded]

    def mapped(self, value):
        """``value`` with a recorded episode id (alone, or as an ``<episode>:<s|c>NNN`` prefix) replaced."""
        if not isinstance(value, str):
            return value
        if value in self.ids:
            return self.ids[value]
        head, _, tail = value.rpartition(":")
        if head and tail[:1] in ("s", "c") and tail[1:].isdigit():
            return f"{self.episode(head)}:{tail}"
        return value

    def send(self, row):
        """Replay one journal row: (ok, result), or None when it can't be replayed here."""
        tool, args = row["tool"], dict(row["args"])
        if tool == "brain_open_episode":
            ok, opened = self.call(tool, args)
            recorded = (row.get("result") or {}).get("id")
            if ok and recorded:
                self.ids[recorded] = opened["id"]
            return ok, opened
        if "episode" in args:
            episode = self.episode(args["episode"])
            if episode is None:
                return None
            args["episode"] = episode
        for key in ("suggestion", "commitment"):
            if key in args:
                args[key] = self.mapped(args[key])
        if tool == "brain_suggest" and row.get("source") in GENERATED and args.get("for"):
            args["candidates"] = checks_for(args["for"], self.pack)
        return self.call(tool, args)


def _winner(result):
    win = (result or {}).get("winner")
    return win.get("item") if isinstance(win, dict) else win


def _outcome(tool, ok, result):
    if tool == "brain_commit":
        return "committed" if ok else (result or {}).get("code", "error")
    if tool == "brain_suggest":
        return _winner(result) if ok else None
    return None


def replay(rows, base_pack, candidate_pack):
    base, cand = Side(base_pack), Side(candidate_pack)
    changes, unreproduced, diverged, replayed = [], 0, 0, 0
    for row in rows:
        tool = row["tool"]
        if not row.get("ok") and not (tool == "brain_commit" and (row.get("error") or {}).get("code") == "vetoed"):
            continue  # a call that failed for another reason changed nothing
        base.now = cand.now = float(row.get("ts") or 0.0)
        if tool == "brain_settle":
            sent = []
            for side in (base, cand):
                suggestion = side.mapped(row["args"].get("suggestion"))
                ok, found = side.call("brain_get_episode", {"episode": suggestion.rsplit(":", 1)[0]})
                sent.append(next((s for s in found.get("suggestions", []) if s.get("id") == suggestion), None)
                            if ok else None)
            items = [e["item"] if e else None for e in sent]
            if items[0] != items[1]:
                diverged += 1
            for side, entry in zip((base, cand), sent):
                if entry is not None and entry.get("outcome") is None and items[0] == items[1]:
                    side.send(row)
            replayed += 1
            continue
        results = [side.send(row) for side in (base, cand)]
        if None in results:
            continue
        replayed += 1
        if tool not in ("brain_commit", "brain_suggest"):
            continue
        before, after = (_outcome(tool, ok, result) for ok, result in results)
        recorded = _outcome(tool, row.get("ok"), row.get("result") if row.get("ok") else row.get("error"))
        if before != recorded:
            unreproduced += 1
        if before != after:
            args = row["args"]
            changes.append({"ts": row.get("ts"), "tool": tool, "episode": args.get("episode"),
                            "subject": args.get("item") or args.get("for") or args.get("need"),
                            "source": row.get("source") or "agent", "before": before, "after": after})
    return {"journal_calls": len(rows), "replayed": replayed, "changed": len(changes), "changes": changes,
            "diverged_settles": diverged, "unreproduced": unreproduced}


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m examples.repo_brain.replay",
                                     description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--base", default="HEAD", help="the Git ref whose pack.json is the current one (HEAD)")
    parser.add_argument("--pack", default=str(PACK_FILE), help="the candidate pack (the working copy)")
    parser.add_argument("--journal", help="the journal to replay (the shared brain's interactions.jsonl)")
    parser.add_argument("--fail-on-change", action="store_true", help="exit 1 if any outcome changes")
    parser.add_argument("--json", action="store_true", help="print the full report as JSON")
    args = parser.parse_args(argv)
    root = os.getcwd()
    journal = args.journal or os.path.join(shared_brain(root), "interactions.jsonl")
    try:
        with open(args.pack, encoding="utf-8") as f:
            candidate = json.load(f)
        report = replay(read_journal(journal), pack_at(args.base, root), candidate)
    except (OSError, ValueError) as error:
        print(f"replay refused: {error}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"{report['replayed']} of {report['journal_calls']} journal calls replayed; {report['changed']} outcomes "
              f"change with the candidate pack; {report['diverged_settles']} settles diverge; "
              f"{report['unreproduced']} differ from what was recorded under the base pack (the journal began mid-history, "
              f"or was recorded under another pack)")
        for c in report["changes"]:
            print(f"  {c['tool']:<13} {c['subject']} ({c['source']}, {c['episode']}): {c['before']} -> {c['after']}")
    return 1 if args.fail_on_change and report["changed"] else 0


if __name__ == "__main__":
    sys.exit(main())
