"""Proactive service: what a real waiter does without being called.

A good waiter reads the table: comes back when guests seem undecided, checks
the food is right a few minutes after it lands, offers another drink when a
glass has been empty a while, offers dessert once plates are finished, and
brings up the bill when the table is done. Never mid-conversation, never twice.

``tick`` is called regularly (a background thread in the server, simulated
minutes in the customer simulator). It fires at most one rule per call, only
after the table has been quiet for the rule's ``idle`` minutes, and each rule
at most once per visit.

Every proactive suggestion is a normal recommendation in the graph, so the
customer's answer ("yes please" / "no thanks") is learned from like any other.
"""

from .recommender import rank
from .restaurant import RESTAURANT_ID

MIN = 60
UNANSWERED_AFTER = 10  # minutes of silence after which a suggestion counts as declined-by-silence


def _quiet_for(waiter, vid):
    v = waiter.g.node(vid).props
    return (waiter.g.clock() - v.get("last_activity_at", v["opened_at"])) / MIN


def _suggest(waiter, vid, category, target=None):
    """Best safe option for the course, as a pending suggestion. None if nothing fits."""
    return waiter._recommend(vid, target, category, skip_kinds=("soft",) if category == "drink" else ())


def _first_main(waiter, vid):
    mains = waiter.course_lines(vid, "main")
    return mains[0].props["item"] if mains else None


# --- rules: (name, idle minutes, when(waiter, vid) -> bool, say(waiter, vid) -> text or None)

def _settle_in_when(w, vid):
    return w._stage(vid) == "ALLERGIES" and w.g.node(vid).props["allergy_check"] == "pending"


def _settle_in_say(w, vid):
    return ("No rush at all. Whenever you're ready, just let me know about any allergies "
            "and what you'd like to drink.")


def _choose_when(stage, category):
    def when(w, vid):
        return w._stage(vid) == stage and not w.course_lines(vid, category) and not w._pending(vid)
    return when


def _choose_say(category, opener):
    def say(w, vid):
        s = _suggest(w, vid, category)
        if s is None:
            return None
        name = w._name(s.item)
        why = "a real favourite tonight" if s.learned > 0 else "one of my favourites"
        return f"{opener} If you'd like a suggestion, the {name} is {why}. Shall I bring you one?"
    return say


def _check_back_when(w, vid):
    lines = w.course_lines(vid, "main")
    if not lines or w.awaiting_kitchen(vid, "main"):  # never ask about a dish that hasn't arrived
        return False
    served = max(l.props["served_at"] for l in lines)
    already_told = any(w.g.node(e.dst).props.get("item") == lines[0].props["item"]
                       for e in w.g.out(vid, "gave_feedback"))
    return not already_told and served + 4 * MIN <= w.g.clock() < w.course_finished_at(vid, "main")


def _check_back_say(w, vid):
    return f"How is the {w._name(_first_main(w, vid))}? Is everything to your liking?"


def _refill_when(w, vid):
    drinks = w.course_lines(vid, "drink")
    if not drinks or w._pending(vid) or not w.course_lines(vid, "main"):
        return False
    last = max(l.props["served_at"] for l in drinks)
    return w.g.clock() - last >= 25 * MIN and w._stage(vid) in ("MAINS", "DESSERT")


def _refill_say(w, vid):
    drinks = sorted(w.course_lines(vid, "drink"), key=lambda l: l.props["served_at"])
    item = drinks[-1].props["item"]
    w._suggest_item(vid, item)
    return f"Can I get you another {w._name(item)}?"


def _dessert_when(w, vid):
    done = w.course_finished_at(vid, "main")
    return (w._stage(vid) == "DESSERT" and not w.course_lines(vid, "dessert") and not w._pending(vid)
            and not w.awaiting_kitchen(vid, "main") and (done is None or w.g.clock() >= done))


def _dessert_say(w, vid):
    main = _first_main(w, vid)
    s = _suggest(w, vid, "dessert", target=main)
    opener = f"I hope you enjoyed the {w._name(main)}." if main else "I hope you enjoyed your meal."
    if s is None:
        return f"{opener} Would you like to see our desserts?"
    return f"{opener} Can I tempt you with a dessert? The {w._name(s.item)} is lovely tonight."


def _bill_when(w, vid):
    v = w.g.node(vid).props
    if v.get("bill_presented") or w._pending(vid) or w.awaiting_kitchen(vid, "dessert"):
        return False  # never bring up the bill while the kitchen is still preparing the dessert
    if v["stage"] == "BILL":
        return True
    if v["stage"] != "DESSERT":
        return False
    done = w.course_finished_at(vid, "dessert")
    if done is not None:
        return w.g.clock() >= done
    return "offer_dessert" in v.get("nudges", []) and _quiet_for(w, vid) >= 5  # offered, not taken


def _bill_say(w, vid):
    w.g.set_props(vid, stage="BILL")
    return "Can I get you anything else, or shall I bring the bill?"


RULES = [
    ("settle_in", 3, _settle_in_when, _settle_in_say),
    ("help_choose_drink", 3, _choose_when("DRINKS", "drink"), _choose_say("drink", "Take your time.")),
    ("help_choose_starter", 4, _choose_when("STARTERS", "starter"),
     _choose_say("starter", "Have you had a chance to look at the starters?")),
    ("help_choose_main", 4, _choose_when("MAINS", "main"),
     _choose_say("main", "Have you decided on your main course?")),
    ("check_back", 2, _check_back_when, _check_back_say),
    ("refill", 2, _refill_when, _refill_say),
    ("offer_dessert", 2, _dessert_when, _dessert_say),
    ("offer_bill", 3, _bill_when, _bill_say),
]


def tick(waiter, vid):
    """Let the waiter act on one open visit, if a real waiter would. Returns the Reply or None."""
    with waiter.g.lock:
        v = waiter.g.node(vid)
        if v is None or v.props["status"] != "open":
            return None
        fired = set(v.props.get("nudges", []))
        quiet = _quiet_for(waiter, vid)
        if quiet >= UNANSWERED_AFTER and waiter._pending(vid):
            waiter._expire_pending(vid)  # silence means "not now"; don't let one question block service
        for name, idle, when, say in RULES:
            if name in fired or quiet < idle or not when(waiter, vid):
                continue
            text = say(waiter, vid)
            if text:
                return waiter.say_proactively(vid, text, name)
        return None


def tick_all(waiter):
    return [r for r in (tick(waiter, vid) for vid in waiter.open_visits()) if r]


__all__ = ["tick", "tick_all", "RULES", "RESTAURANT_ID"]
