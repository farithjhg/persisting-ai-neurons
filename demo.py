"""Validation scenario: several customers over several nights, with restarts.

    python demo.py                # uses a fresh temporary brain
    python demo.py ./brain        # keeps the brain on disk so you can inspect events.jsonl
    python demo.py --llm          # Claude understands the customers (needs the Anthropic SDK + credentials)

What it shows:
  1. A full visit from arrival to payment: the waiter asks about allergies first, then drinks,
     starter, an allergen question, main, wine, bill.
  2. Learning: guests keep turning down the Malbec with the ribeye and choosing the Rioja,
     so the waiter changes its recommendation, against the sommelier's original ranking.
  3. Persistence: the process "dies" and the brain wakes up from disk with the same knowledge.
  4. A conversation interrupted by a restart continues where it stopped.
  5. Safety: a nut allergy hides unsafe options and blocks an unsafe order; learning never overrides it.
"""

import argparse
import shutil
import tempfile
import time

from examples.waiter_brain import open_brain, Waiter
from examples.waiter_brain.consolidation import learned_synapses

DAY = 86400.0


class Clock:
    """Simulated time that starts a week ago, so the nights end before the real now and what the brain learned has
    barely decayed when a real-time process (the server, an MCP session) opens it afterwards. A fixed date in the past
    would leave learned synapses halved once per 30 days since."""

    def __init__(self):
        self.now = time.time() - 7 * DAY

    def __call__(self):
        return self.now


def visit(waiter, table, lines, title):
    print(f"\n=== {title} (table {table}) ===")
    r = waiter.open_visit(table)
    print(f"  WAITER  : {r.text}")
    for text in lines:
        if callable(text):  # the customer reacts to what the waiter just said
            text = text(r.text)
        r = waiter.handle(r.visit_id, text)
        print(f"  CUSTOMER: {text}")
        print("  WAITER  : " + r.text.replace("\n", "\n            ") + f"   [{r.intent} -> {r.stage}]")
    return r.visit_id


def prefers_rioja(waiter_said):
    return "Yes please" if "Rioja" in waiter_said else "Actually, I'd prefer the Rioja"


def show_learning(g, dish="item:ribeye-steak"):
    print(f"  learned synapses from {dish}:")
    for src, dst, w in learned_synapses(g):
        if src == dish:
            print(f"    -> {dst:<22} {w:+.3f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("brain", nargs="?", help="keep the brain in this directory")
    ap.add_argument("--llm", action="store_true", help="let Claude understand the customers")
    args = ap.parse_args()
    path = args.brain or tempfile.mkdtemp(prefix="waiter-brain-")
    temp = args.brain is None
    clock = Clock()

    def wake():
        w = Waiter(open_brain(path, clock=clock, durable=False))
        if args.llm:
            from examples.waiter_brain.llm import LLMUnderstander
            w.nlu = LLMUnderstander(w.g)
        return w

    try:
        waiter = wake()
        visit(waiter, 4, ["Hello! No allergies here.", "A sparkling water please", "What's in the garlic prawns?",
                          "We'll have the garlic prawns", "I'll have the ribeye steak", "Yes please",
                          "Does the chocolate brownie contain nuts?", "No dessert, thanks",
                          "The bill please", "I'll pay by card"], "Night 1: first guests ever")
        show_learning(waiter.g)

        for night in (2, 3, 4):
            clock.now += DAY
            visit(waiter, 7, ["Two Estrellas please", "No", "No starter, thanks", "The ribeye please",
                              prefers_rioja, "That's all", "Here you go, card"],
                  f"Night {night}: guests prefer Rioja with their steak")
            show_learning(waiter.g)

        print("\n*** process stops; brain is only on disk now ***")
        waiter.g.log.close()
        waiter = wake()
        print(f"*** brain woke up: {waiter.g.stats()} ***")
        show_learning(waiter.g)

        clock.now += DAY
        vid = visit(waiter, 2, ["None of us, thanks", "A cola please", "Ribeye steak for me"],
                    "Night 5: the waiter now leads with the Rioja ... then the power goes out")
        waiter.g.log.close()
        waiter = wake()
        print(f"\n*** restarted; still-open visits: {waiter.open_visits()} ***")
        for text in ["Yes please", "Can I see the desserts?", "A lemon sorbet", "The bill please", "Cash"]:
            r = waiter.handle(vid, text)
            print(f"  CUSTOMER: {text}")
            print("  WAITER  : " + r.text.replace("\n", "\n            ") + f"   [{r.intent} -> {r.stage}]")

        visit(waiter, 9, ["Yes", "Nuts", "Can I see the desserts?",
                          "Is the pear salad safe for me?", "I'll have the chocolate brownie",
                          "Recommend a dessert", "Yes", "Bill please", "Card"],
              "Night 5: a guest with a nut allergy")

        print(f"\nBrain on disk: {path}/events.jsonl")
        print(f"Final graph: {waiter.g.stats()}")
        print(f"How customer messages were understood: {waiter.understanding_stats()}")
        waiter.g.log.close()
    finally:
        if temp:
            shutil.rmtree(path, ignore_errors=True)


if __name__ == "__main__":
    main()
