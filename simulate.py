"""Seat simulated customers at tables and let them dine with the virtual waiter.

    python3 simulate.py                          # every persona, one after another, offline
    python3 simulate.py --persona nut_allergy    # just one
    python3 simulate.py --llm-customer           # Claude role-plays the guests
    python3 simulate.py --llm-waiter             # Claude understands the guests
    python3 simulate.py --brain ./brain          # keep what the waiter learns

ANTHROPIC_API_KEY is read from the environment or from a .env file (current directory or a parent).
If the key is not scoped to a workspace, also set ANTHROPIC_WORKSPACE_ID.

Against a running server (a real HTTP client, like the phone that scanned the QR code):

    python3 -m examples.waiter_brain.server --brain ./brain --speed 60 --print-qr --nlu rules
    python3 simulate.py --http <QR payload printed for a table> --speed 60

Each customer scans the QR code on their table, and the waiter takes it from there.
"""

import argparse
import shutil
import tempfile

from examples.waiter_brain import Waiter, open_brain
from examples.waiter_brain.customer import PERSONAS, HttpChannel, InProcessChannel, LLMMind, ScriptedMind, dine
from examples.waiter_brain.orchestrator import Orchestrator
from examples.waiter_brain.restaurant import qr_payload


class Clock:
    def __init__(self):
        self.now = 1_760_000_000.0

    def __call__(self):
        return self.now


def report(waiter, vid, transcript):
    v = waiter.g.node(vid).props if waiter and vid else {}
    called = sum(1 for _, who, _ in transcript if who == "event")
    minutes = transcript[-1][0] if transcript else 0
    return {"minutes": minutes, "turns": sum(1 for _, who, _ in transcript if who == "customer"),
            "paid": v.get("paid_total"), "proactive": v.get("nudges", []),
            "called_waiter": called, "allergy_check": v.get("allergy_check"),
            "staff_alert": v.get("staff_reason")}


def main():
    from dotenv import find_dotenv, load_dotenv

    load_dotenv(find_dotenv(usecwd=True))
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--persona", choices=sorted(PERSONAS), action="append",
                    help="who comes to dinner (repeatable; default: everyone)")
    ap.add_argument("--llm-customer", action="store_true", help="Claude role-plays the customers")
    ap.add_argument("--llm-waiter", action="store_true", help="Claude understands the customers")
    ap.add_argument("--brain", help="directory to keep the brain in (default: a temporary one)")
    ap.add_argument("--http", metavar="QR_URL", help="dine against a running server via this table's QR payload")
    ap.add_argument("--speed", type=float, default=60.0, help="with --http: the server's --speed")
    args = ap.parse_args()

    personas = [PERSONAS[p] for p in (args.persona or PERSONAS)]
    mind_for = (lambda p: LLMMind(p)) if args.llm_customer else (lambda p: ScriptedMind(p))

    if args.http:
        for persona in personas:
            print(f"\n=== {persona.name}: {persona.description}")
            transcript = dine(mind_for(persona), HttpChannel(speed=args.speed), args.http)
            print(f"--- {persona.name}: {transcript[-1][0]} min, {len(transcript)} messages")
        return

    path = args.brain or tempfile.mkdtemp(prefix="waiter-sim-")
    clock = Clock()
    waiter = Waiter(open_brain(path, clock=clock, durable=False))
    if args.llm_waiter:
        from examples.waiter_brain.llm import LLMUnderstander
        waiter.nlu = LLMUnderstander(waiter.g)
    results = []
    try:
        for table, persona in enumerate(personas, start=1):
            print(f"\n=== Table {table}: {persona.name} ({persona.description})")
            channel = InProcessChannel(waiter, clock)
            transcript = dine(mind_for(persona), channel, qr_payload(waiter.g, table))
            results.append((table, persona.name, report(waiter, channel.vid, transcript)))
            clock.now += 3 * 3600  # the next guests arrive later in the evening

        print("\n=== Service report")
        for table, name, r in results:
            print(f"table {table} {name:<12} {r['minutes']:>5.1f} min  paid {r['paid'] or '-':>6}  "
                  f"allergies: {r['allergy_check']:<8} waiter called over: {r['called_waiter']}  "
                  f"proactive: {', '.join(r['proactive']) or '-'}")
            if r["staff_alert"]:
                print(f"         STAFF ALERT: {r['staff_alert']}")
        print(f"\nHow customer messages were understood: {waiter.understanding_stats()}")

        clock.now += 2 * 86400  # two quiet days later, the brain sleeps on it
        orch = Orchestrator(waiter)
        done = orch.cycle()
        a = orch.awareness()
        print("\n=== Two days later: the orchestrator's cycle")
        print(f"stored away: {', '.join(done['archived']) or '-'}   pruned: {len(done['pruned'])}   "
              f"compacted: {done['compacted']}")
        print(f"active memory: {a['active_memory']}   stored away: {a['stored_away']['visits']} visits")
        print("most active neurons: " + ", ".join(f"{m['neuron']} ({m['uses']})" for m in a["most_active"][:3]))
        print("strongest synapses: " + ", ".join(f"{k} {w:+.2f}" for k, w in a["strongest_synapses"][:3]))
        waiter.g.log.close()
    finally:
        if not args.brain:
            shutil.rmtree(path, ignore_errors=True)


if __name__ == "__main__":
    main()
