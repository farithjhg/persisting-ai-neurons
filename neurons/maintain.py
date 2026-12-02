"""Maintenance of a brain directory from the command line (``neurons.store`` does the work):

    python -m neurons.maintain compact --brain DIR          snapshot and empty the log (a brain no process holds)
    python -m neurons.maintain inspect --brain DIR          stats and learned weights as JSON, read-only (no lock)
    python -m neurons.maintain repair --brain DIR [--apply] find, and with --apply move aside, a damaged log tail
    python -m neurons.maintain verify --brain DIR           check every checksum and replay, read-only
    python -m neurons.maintain export --brain DIR --out F [--knowledge-only]   one compressed, checksummed file
    python -m neurons.maintain import --brain NEWDIR --from F                  restore it into an empty directory
    python -m neurons.maintain hygiene --brain DIR [--head SHA]   is what it knows still sound? findings, read-only
    python -m neurons.maintain map --brain DIR                    every neuron, synapse, episode and lesson, read-only
    python -m neurons.maintain token-hash < token                              a caller's hash for NEURONS_CALLERS_FILE
"""

import argparse
import hashlib
import json
import os
import sys

from . import hygiene
from .store import BrainLockedError, compact, export_brain, import_brain, inspect, open_brain, repair, verify


def main(argv=None):
    """``python -m neurons.maintain compact|inspect|repair --brain DIR``: compact or repair a brain no process holds (the
    lock is taken), or inspect one read-only while another process holds it."""
    parser = argparse.ArgumentParser(prog="python -m neurons.maintain", description="Maintain a brain directory.")
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("compact", help="snapshot the brain and empty its event log (removes deleted data from disk)")
    cmd.add_argument("--brain", required=True, help="the brain directory")
    cmd = sub.add_parser("inspect", help="print the brain's stats and learned weights as JSON, read-only (no lock)")
    cmd.add_argument("--brain", required=True, help="the brain directory")
    cmd.add_argument("--hygiene", action="store_true", help="add the hygiene report under \"hygiene\"")
    cmd.add_argument("--head", help="the repository's current commit: a lesson proven at another is stale")
    cmd = sub.add_parser("hygiene", help="is what the brain knows still sound? findings only, read-only (no lock)")
    cmd.add_argument("--brain", required=True, help="the brain directory")
    cmd.add_argument("--head", help="the repository's current commit: a lesson proven at another is stale")
    cmd = sub.add_parser("map", help="every neuron, synapse, episode and lesson as JSON, read-only (no lock)")
    cmd.add_argument("--brain", required=True, help="the brain directory")
    cmd = sub.add_parser("verify", help="check every checksum and replay the brain, read-only (no lock)")
    cmd.add_argument("--brain", required=True, help="the brain directory")
    cmd = sub.add_parser("export", help="write the brain to one compressed, checksummed file (read-only, no lock)")
    cmd.add_argument("--brain", required=True, help="the brain directory")
    cmd.add_argument("--out", required=True, help="the file to write, e.g. repo-brain.neurons.gz")
    cmd.add_argument("--knowledge-only", action="store_true", help="leave the episodes out")
    cmd = sub.add_parser("import", help="restore an export into an empty brain directory")
    cmd.add_argument("--brain", required=True, help="the new brain directory")
    cmd.add_argument("--from", dest="source", required=True, help="the export file")
    sub.add_parser("token-hash", help="print the SHA-256 of a token read from stdin, for a callers file")
    cmd = sub.add_parser("repair", help="find the first unreadable line of the log; --apply moves it and what follows")
    cmd.add_argument("--brain", required=True, help="the brain directory")
    cmd.add_argument("--apply", action="store_true", help="move the damaged lines aside (without it, only report)")
    args = parser.parse_args(argv)
    if args.command == "token-hash":
        token = sys.stdin.readline().rstrip("\r\n")
        if not token:
            parser.error("give the token on stdin")
        print(hashlib.sha256(token.encode()).hexdigest())
        return 0
    if args.command == "import":
        try:
            print(json.dumps(import_brain(args.source, args.brain), sort_keys=True))
        except (FileExistsError, ValueError, OSError) as error:
            print(f"import refused: {error}", file=sys.stderr)
            return 1
        return 0
    if not os.path.isdir(args.brain):
        parser.error(f"{args.brain}: no such brain directory")
    if args.command == "map":
        from .brainmap import brain_map
        print(json.dumps(brain_map(open_brain(args.brain, read_only=True)), sort_keys=True))
        return 0
    if args.command == "verify":
        report = verify(args.brain)
        print(json.dumps(report, sort_keys=True))
        return 0 if report["ok"] else 1
    if args.command == "export":
        print(json.dumps(export_brain(open_brain(args.brain, read_only=True), args.out,
                                      knowledge_only=args.knowledge_only), sort_keys=True))
        return 0
    if args.command in ("inspect", "hygiene"):
        graph = open_brain(args.brain, read_only=True)
        journal = os.path.join(args.brain, "interactions.jsonl")
        journal = journal if os.path.exists(journal) else None
        if args.command == "hygiene":
            found = hygiene.report(graph, journal=journal, head=args.head)
            print(json.dumps(found, sort_keys=True))
            return 0 if found["ok"] else 1
        out = inspect(graph)
        if args.hygiene:
            out["hygiene"] = hygiene.report(graph, journal=journal, head=args.head)
        print(json.dumps(out, sort_keys=True))
        return 0
    if args.command == "repair":
        try:
            print(json.dumps(repair(args.brain, apply=args.apply), sort_keys=True))
        except BrainLockedError as error:
            print(f"{error}; stop it there first", file=sys.stderr)
            return 2
        return 0
    try:
        graph = open_brain(args.brain)
    except BrainLockedError as error:
        print(f"{error}; stop it there, or use the admin route or the brain_compact tool", file=sys.stderr)
        return 2
    try:
        print(json.dumps(compact(graph)))
    finally:
        graph.log.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
