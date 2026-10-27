"""Pilot replay command line: ``check`` validates the partner's inputs; ``replay`` runs them through the trust core.

    python -m examples.pilot.replay check  --catalogue catalogue.json --transcripts transcripts.jsonl
    python -m examples.pilot.replay replay --catalogue catalogue.json --transcripts transcripts.jsonl --out results/
"""

import argparse
import sys

from neurons.trust import dispatch  # noqa: F401  (every replay write goes through it, with a role)

from . import inputs


class Replay:
    """Shadow replay of answered transcripts through an in-memory trust core."""

    def __init__(self, catalogue):
        self.catalogue = catalogue

    def run(self, records):
        raise NotImplementedError("the replay arrives in the next step")


def _load(arguments):
    catalogue = inputs.read_catalogue(arguments.catalogue)
    records = inputs.read_transcripts(arguments.transcripts)
    return catalogue, records


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m examples.pilot.replay", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "replay"):
        command = commands.add_parser(name)
        command.add_argument("--catalogue", required=True)
        command.add_argument("--transcripts", required=True)
        if name == "replay":
            command.add_argument("--out", required=True)
    arguments = parser.parse_args(argv)
    try:
        catalogue, records = _load(arguments)
    except inputs.InputError as error:
        for problem in error.problems:
            print(problem, file=sys.stderr)
        print(f"{len(error.problems)} problem(s); nothing was replayed", file=sys.stderr)
        return 1
    if arguments.command == "check":
        for name, value in inputs.summary(catalogue, records).items():
            print(f"{name}: {value}")
        print("inputs are valid")
        return 0
    raise NotImplementedError("the replay arrives in the next step")


if __name__ == "__main__":
    sys.exit(main())
