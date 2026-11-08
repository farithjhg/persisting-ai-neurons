"""The virtual waiter: runs one visit per table from arrival to payment.

Each customer message is (1) understood, (2) written into the visit's episodic
graph, (3) answered from FACT + LEARNED knowledge behind the allergen guard,
and (4) moves the service stage forward. Paying closes the visit and triggers
consolidation, so the next table is served by a slightly wiser waiter.

The "mouth" here is plain templates; it could be replaced by an LLM that only
verbalizes what this module decided.
"""

from dataclasses import dataclass, replace

from . import consolidation
from .graph import EPISODIC, FACT, LEARNED, edge_key
from .nlu import RuleBasedUnderstander
from .privacy import mask
from .recommender import rank
from .restaurant import (RESTAURANT_ID, api_visit_ids, menu_items, reserve_visit_ids, seed, stage_for_category,
                         stage_order, stage_prompt, table_by_number, table_by_token)
from .safety import allergen_name, allergens_of, allergy_label, conflicts, has_allergen_data, is_unknown

NO_INFO = "there is no ingredient information on file for it, so please check with the staff"


class VisitClosed(Exception):
    pass


class UnknownTable(Exception):
    pass


class TicketConflict(Exception):
    """A kitchen ticket can't make that move (e.g. a served or cancelled ticket back to preparing)."""


# Kitchen ticket moves staff can make. Cancelling happens only through an allergy cancellation.
TICKET_MOVES = {"new": {"preparing", "served"}, "preparing": {"served"}}


# Simulated kitchen and dining times (minutes). When the kitchen marks a ticket served, that real time
# replaces the simulated one (see move_ticket).
PREP_MINUTES = {"drink": 3, "starter": 12, "main": 20, "dessert": 8}
EAT_MINUTES = {"drink": 0, "starter": 12, "main": 25, "dessert": 10}
HOLD_AT_LEAST = 45  # minutes a dish being prepared can hold back the service (3x its preparation time, at least)


@dataclass
class Reply:
    text: str
    stage: str
    intent: str
    visit_id: str
    closed: bool = False


def euros(x):
    return f"€{x:.2f}"


class Waiter:
    # A table quiet for this long has left: the visit is abandoned (closed, and learned from) and the table is free.
    abandon_after_minutes = 240

    def __init__(self, graph, understander=None):
        self.g = graph
        self.g.protected_types = frozenset({'allergen'})
        self.g.protected_relations = frozenset({'has_allergen'})
        seed(graph)
        self.nlu = understander or RuleBasedUnderstander(graph)

    # ---------------------------------------------------------------- public

    def open_visit(self, table):
        with self.g.lock:
            # A persistent counter: counting visits would reuse numbers once old visits are archived.
            r = self.g.node(RESTAURANT_ID).props
            n = max(r.get("visits_opened", max([int(v.id.split(":")[1]) for v in self.g.find(type="visit")] or [0])),
                    api_visit_ids(self.g)) + 1  # the episode API numbers `visit` episodes from the same counter
            while self.g.node(f"visit:{n:04d}") is not None:
                n += 1
            self.g.set_props(RESTAURANT_ID, visits_opened=n)
            reserve_visit_ids(self.g, n)
            vid = f"visit:{n:04d}"
            self.g.add_node(vid, "visit", EPISODIC, table=mask(str(table)), stage="GREETING",
                            status="open", turns=0, opened_at=self.g.clock(), allergy_check="pending",
                            allergy_question_open=True, nudges=[])
            table_node = table_by_number(self.g, table)
            if table_node:
                self.g.add_edge(vid, "at_table", table_node.id, EPISODIC)
            text = stage_prompt(self.g, "GREETING") + " " + stage_prompt(self.g, "ALLERGIES")
            self.g.set_props(vid, stage="ALLERGIES")
            self._say(vid, "waiter", text, "open")
            return Reply(text, "ALLERGIES", "open", vid)

    def scan(self, token):
        """A guest scanned the QR code on a table: seat them, or join the party already there."""
        with self.g.lock:
            table = table_by_token(self.g, token)
            if table is None:
                raise UnknownTable(token)
            for e in self.g.inn(table.id, "at_table"):
                visit = self.g.node(e.src)
                if visit.props["status"] == "open":
                    if self.quiet_minutes(visit.id) >= self.abandon_after_minutes:
                        self.abandon_visit(visit.id)  # the previous party left: this scan is a new one
                        continue
                    text = "Welcome, you've joined your table. Just tell me whenever you're ready."
                    self._say(visit.id, "waiter", text, "join")
                    return Reply(text, visit.props["stage"], "join", visit.id)
            return self.open_visit(table.props["number"])

    def quiet_minutes(self, vid):
        """Minutes since anyone at this table said anything (or since it was seated)."""
        v = self.g.node(vid).props
        return (self.g.clock() - v.get("last_activity_at", v["opened_at"])) / 60.0

    def abandon_visit(self, vid):
        """The party left without paying, or never came back. The visit closes as abandoned and the brain still
        learns from what happened (suggestions taken, dishes ordered, feedback given), exactly once."""
        with self.g.lock:
            self._visit(vid)  # VisitClosed if it is already closed
            self._expire_pending(vid)
            self.g.set_props(vid, status="closed", outcome="abandoned", closed_at=self.g.clock())
            consolidation.consolidate(self.g, vid)
            return vid

    def say_proactively(self, vid, text, rule):
        """The waiter speaks first, as a real waiter does when coming back to the table."""
        with self.g.lock:
            self._visit(vid)
            self.g.set_props(vid, nudges=self.g.node(vid).props.get("nudges", []) + [rule])
            self._say(vid, "waiter", text, f"proactive:{rule}")
            return Reply(text, self._stage(vid), f"proactive:{rule}", vid)

    def messages_after(self, vid, turn):
        utts = [self.g.node(e.dst) for e in self.g.out(vid, "said")]
        return [{"turn": u.props["turn"], "speaker": u.props["speaker"], "text": u.props["text"],
                 "intent": u.props["intent"]}
                for u in sorted(utts, key=lambda u: u.props["turn"]) if u.props["turn"] > turn]

    def open_visits(self):
        return sorted(n.id for n in self.g.find(type="visit", status="open"))

    def handle(self, vid, text):
        # Personal data is masked first, so the understanding layer (an LLM), the visit graph and every file
        # on disk only ever see the masked text.
        text = mask(text)
        with self.g.lock:
            self._visit(vid)
            intent = self.nlu.understand(text, context=self._context(vid))
            utt = self._say(vid, "customer", text, intent.name, source=intent.source)
            for ref in [i for i, _ in intent.items] + intent.allergens + intent.declare:
                self.g.add_edge(utt, "mentions", ref, EPISODIC)
                self.g.activate(ref)
            parts = []
            if intent.declare and intent.name != "declare_allergy":  # heard alongside another request
                parts.append(self._declare(vid, intent.declare))
            elif intent.no_allergies and intent.name != "no_allergies" and not self._allergies(vid):
                self._confirm_allergies(vid, "none")
            if "[card]" in text:
                parts.append("For your safety I've hidden that card number; please don't type card details here.")
                if intent.name == "pay":  # never close a visit because card digits were typed
                    intent = replace(intent, name="ask_bill")
            if intent.staff and intent.name == "pay":  # the person comes to the table before the visit closes
                intent = replace(intent, name="ask_bill")
            parts.append(getattr(self, "_on_" + intent.name)(vid, intent))
            if intent.staff and self.g.node(vid).props["status"] == "open":
                self._call_staff(vid, intent.text)
                parts.append("A member of our team is on the way to your table too.")
            answer = " ".join(parts)
            if intent.name != "confirm_allergies":  # that answer is the allergy question itself
                answer = self._remind_allergies(vid, answer)
            self._say(vid, "waiter", answer, intent.name)
            v = self.g.node(vid).props
            return Reply(answer, v["stage"], intent.name, vid, v["status"] == "closed")

    def staff_alerts(self):
        """Open visits that need a person: the guest asked for one, or complained."""
        return [{"visit": v.id, "table": v.props["table"], "reason": v.props.get("staff_reason", "")}
                for v in sorted(self.g.find(type="visit", status="open"), key=lambda v: v.id)
                if v.props.get("needs_staff")]

    def resolve_alert(self, vid):
        """A person has been to the table. Returns False when there was no alert to resolve."""
        with self.g.lock:
            v = self.g.node(vid)
            if v is None or v.type != "visit":
                raise KeyError(vid)
            if not v.props.get("needs_staff"):
                return False
            self.g.set_props(vid, needs_staff=False, staff_resolved_at=self.g.clock())
            return True

    def tickets(self, status=None):
        """Kitchen tickets, oldest first, with the table's declared allergies as they are now."""
        with self.g.lock:
            found = [n for n in self.g.find(type="ticket") if status is None or n.props["status"] == status]
            return [self._ticket_view(n) for n in sorted(found, key=lambda n: (n.props["ordered_at"], n.id))]

    def move_ticket(self, tid, status):
        """Staff move a ticket along. Marking it served sets the real serving time on the order line,
        which the proactive service follows from then on."""
        with self.g.lock:
            t = self.g.node(tid)
            if t is None or t.type != "ticket":
                raise KeyError(tid)
            if status not in TICKET_MOVES.get(t.props["status"], set()):
                raise TicketConflict(f"{tid} is {t.props['status']}; it can't become {status}")
            now = self.g.clock()
            self.g.set_props(tid, status=status, **({"served_at": now} if status == "served" else {}))
            if status == "served":
                self.g.set_props(t.props["line"], served_at=now, served_reported=True)
            return self._ticket_view(self.g.node(tid))

    def _ticket_view(self, t):
        p = t.props
        return {"id": t.id, "visit": p["visit"], "table": self.g.node(p["visit"]).props["table"],
                "item": p["item"], "name": self._name(p["item"]), "qty": p["qty"], "status": p["status"],
                "allergies": [allergen_name(self.g, a) for a in self._allergies(p["visit"])],
                "ordered_at": p["ordered_at"], "served_at": p.get("served_at")}

    def bill(self, vid):
        lines = {}
        for e in self.g.out(vid, "ordered"):
            line = self.g.node(e.dst)
            if line.props.get("cancelled"):
                continue
            item = line.props["item"]
            entry = lines.setdefault(item, {"item": item, "name": self._name(item), "qty": 0,
                                            "unit_price": line.props["unit_price"]})
            entry["qty"] += line.props["qty"]
        rows = sorted(lines.values(), key=lambda r: r["name"])
        for r in rows:
            r["subtotal"] = round(r["qty"] * r["unit_price"], 2)
        return {"lines": rows, "total": round(sum(r["subtotal"] for r in rows), 2)}

    def transcript(self, vid):
        utts = [self.g.node(e.dst) for e in self.g.out(vid, "said")]
        return [(u.props["speaker"], u.props["text"]) for u in sorted(utts, key=lambda u: u.props["turn"])]

    # --------------------------------------------------------------- helpers

    def _visit(self, vid):
        v = self.g.node(vid)
        if v is None or v.type != "visit":
            raise KeyError(vid)
        if v.props["status"] == "closed":
            raise VisitClosed(vid)
        return v

    def _stage(self, vid):
        return self.g.node(vid).props["stage"]

    def _name(self, item):
        return self.g.node(item).props["name"]

    def _say(self, vid, speaker, text, intent, **extra):
        turn = self.g.node(vid).props["turns"] + 1
        self.g.set_props(vid, turns=turn)
        uid = f"{vid}:u{turn:03d}"
        now = self.g.clock()
        self.g.set_props(vid, last_activity_at=now)
        self.g.add_node(uid, "utterance", EPISODIC, speaker=speaker, text=text, intent=intent, turn=turn,
                        at=now, **extra)
        self.g.add_edge(vid, "said", uid, EPISODIC)
        return uid

    def _context(self, vid):
        """What the understanding layer may know about this visit."""
        pending = self._pending(vid)
        suggestion = None
        if pending:
            suggestion = self._name(pending.props["item"])
            if pending.props["for_item"]:
                suggestion += f" (with the {self._name(pending.props['for_item'])})"
        return {"stage": self._stage(vid), "pending_suggestion": suggestion,
                "allergy_question_open": bool(self.g.node(vid).props.get("allergy_question_open")),
                "checking_back": self._last_waiter_intent(vid) == "proactive:check_back",
                "declared_allergies": [allergen_name(self.g, a) for a in self._allergies(vid)],
                "recent": self.transcript(vid)[-6:]}

    def _remind_allergies(self, vid, answer):
        """The table moved on without answering the allergy question: ask once more,
        instead of the next-course question, so there is only one question on the table."""
        v = self.g.node(vid).props
        if v["allergy_check"] != "pending" or v["stage"] == "ALLERGIES":
            return answer
        if v.get("allergy_reminded"):
            self.g.set_props(vid, allergy_question_open=False)  # asked twice; staff see it as unanswered
            return answer
        self.g.set_props(vid, allergy_reminded=True, allergy_question_open=True)
        prompt = stage_prompt(self.g, v["stage"])
        if answer.endswith(prompt):
            answer = answer[: -len(prompt)].rstrip()
        return answer + " Before I go on, does anyone at the table have any food allergies or intolerances?"

    def _last_waiter_intent(self, vid):
        said = [m for m in self.messages_after(vid, 0) if m["speaker"] == "waiter"]
        return said[-1]["intent"] if said else None

    def course_lines(self, vid, category):
        return [l for l in self._ordered_lines(vid)
                if self.g.node(l.props["item"]).props["category"] == category]

    def course_finished_at(self, vid, category):
        """When the table will have finished eating this course (None if not ordered)."""
        lines = self.course_lines(vid, category)
        if not lines:
            return None
        return max(l.props["served_at"] for l in lines) + EAT_MINUTES[category] * 60

    def awaiting_kitchen(self, vid, category):
        """The kitchen is preparing a dish of this course and hasn't reported it served: the simulated
        serving time doesn't apply, so the service waits for the kitchen. Only for so long: a ticket nobody
        marks served must not stall the table forever."""
        hold = max(3 * PREP_MINUTES[category], HOLD_AT_LEAST) * 60
        now = self.g.clock()
        return any(t.props["status"] == "preparing" and now < t.props["ordered_at"] + hold
                   for l in self.course_lines(vid, category)
                   for t in (self.g.node(e.dst) for e in self.g.out(l.id, "ticket")))

    def _main_in_progress(self, vid):
        done = self.course_finished_at(vid, "main")
        return self.awaiting_kitchen(vid, "main") or (done is not None and self.g.clock() < done)

    def _confirm_allergies(self, vid, status):
        self.g.set_props(vid, allergy_check=status, allergy_question_open=False)
        if self._stage(vid) == "ALLERGIES":
            self.g.set_props(vid, stage="DRINKS")

    def _declare(self, vid, allergens):
        new = [a for a in allergens if a not in self._allergies(vid)]
        for a in new:
            self.g.add_edge(vid, "declares_allergy", a, EPISODIC)
        self._confirm_allergies(vid, "declared")
        names = ", ".join(allergy_label(self.g, a) for a in allergens)
        text = f"Noted: I've flagged a {names} allergy for your table and informed the kitchen."
        for line in self._ordered_lines(vid):
            bad = conflicts(self.g, line.props["item"], allergens)
            if bad:
                self.g.set_props(line.id, cancelled=True, cancel_reason="allergy")
                for e in self.g.out(line.id, "ticket"):
                    if self.g.node(e.dst).props["status"] != "served":  # a served ticket keeps its history
                        self.g.set_props(e.dst, status="cancelled")
                text += f" Heads-up: {self._conflict_text(line.props['item'], bad)}, so I've cancelled it."
        return text

    def understanding_stats(self):
        """How each customer utterance was understood: rules, llm, or fallback after an LLM failure."""
        counts = {}
        for n in self.g.find(type="utterance", speaker="customer"):
            src = n.props.get("source", "rules")
            counts[src] = counts.get(src, 0) + 1
        return counts

    def _allergies(self, vid):
        return [e.dst for e in self.g.out(vid, "declares_allergy")]

    def _recs(self, vid):
        return [self.g.node(e.dst) for e in self.g.out(vid, "recommended")]

    def _pending(self, vid):
        pending = [r for r in self._recs(vid) if r.props["outcome"] == "pending"]
        return pending[-1] if pending else None

    def _expire_pending(self, vid):
        for r in self._recs(vid):
            if r.props["outcome"] == "pending":
                self.g.set_props(r.id, outcome="ignored")

    def _ordered_lines(self, vid):
        return [self.g.node(e.dst) for e in self.g.out(vid, "ordered")
                if not self.g.node(e.dst).props.get("cancelled")]

    def _last_food(self, vid):
        for cat in ("main", "starter"):
            for line in reversed(self._ordered_lines(vid)):
                if self.g.node(line.props["item"]).props["category"] == cat:
                    return line.props["item"]
        return None

    def _advance_after(self, vid, category):
        order = stage_order(self.g)
        stage = stage_for_category(self.g, category)
        if stage is None:
            return False
        target = order.index(stage) + 1
        if target > order.index(self._stage(vid)):
            self.g.set_props(vid, stage=order[target])
            return True
        return False

    def _recommend(self, vid, target, category, kind=None, skip_kinds=()):
        rejected = {r.props["item"] for r in self._recs(vid) if r.props["outcome"] == "rejected"}
        ordered = {l.props["item"] for l in self._ordered_lines(vid)}
        options = [s for s in rank(self.g, target, category, kind, self._allergies(vid), rejected | ordered)
                   if self.g.node(s.item).props["kind"] not in skip_kinds]
        if not options:
            return None
        best = options[0]
        self._suggest_item(vid, best.item, target, score=best.score, prior=best.prior, learned=best.learned)
        source = target or RESTAURANT_ID
        rel = "pairs_with" if target else "popular"
        self.g.activate(best.item, edge_key(source, rel, best.item, FACT) if target else None,
                        edge_key(source, rel, best.item, LEARNED))
        return best

    def _suggest_item(self, vid, item, target=None, **why):
        """Record a suggestion the customer can answer with "yes" or "no thanks"."""
        if conflicts(self.g, item, self._allergies(vid)):
            raise ValueError(f"refusing to suggest {item}: unsafe for this table")
        self._expire_pending(vid)
        rid = f"{vid}:r{len(self._recs(vid)) + 1:03d}"
        self.g.add_node(rid, "recommendation", EPISODIC, item=item, for_item=target, outcome="pending", **why)
        self.g.add_edge(vid, "recommended", rid, EPISODIC)
        self.g.add_edge(rid, "suggests", item, EPISODIC)
        if target:
            self.g.add_edge(rid, "for", target, EPISODIC)
        return rid

    def _pitch(self, s, target):
        node = self.g.node(s.item).props
        if target:
            dish = self._name(target)
            if s.learned > s.prior and s.learned > 0:
                why = f"it has become a real favourite with guests who order the {dish}"
            elif s.prior > 0:
                why = f"it pairs beautifully with the {dish}"
            else:
                why = f"it goes nicely with the {dish}"
        else:
            why = "it's very popular with our guests" if s.learned > 0 else "it's one of my personal favourites"
        return f"May I suggest the {node['name']} ({euros(node['price'])})? {why[0].upper() + why[1:]}."

    def _conflict_text(self, item, found):
        if is_unknown(found):  # missing data: say so, never claim what it contains
            names = ", ".join(allergen_name(self.g, a) for a in found)
            return f"the {self._name(item)} has no ingredient information on file (it may contain {names})"
        parts = [f"{allergen_name(self.g, a)} (from {', '.join(src)})" for a, src in found.items()]
        return f"the {self._name(item)} contains {', '.join(parts)}"

    def _bill_text(self, vid):
        b = self.bill(vid)
        rows = [f"  {r['qty']}x {r['name']:<24} {euros(r['subtotal']):>8}" for r in b["lines"]]
        return "Here is your bill:\n" + "\n".join(rows) + f"\n  {'Total':<27} {euros(b['total']):>8}"

    # -------------------------------------------------------------- handlers

    def _on_greet(self, vid, intent):
        return "Hello! " + stage_prompt(self.g, self._stage(vid))

    def _on_unknown(self, vid, intent):
        return "Sorry, I didn't quite catch that. " + stage_prompt(self.g, self._stage(vid))

    def _on_ask_menu(self, vid, intent):
        stage_cat = self.g.node(f"stage:{self._stage(vid)}").props["category"]
        category = "drink" if intent.kind else (intent.category or stage_cat or "main")
        allergies = self._allergies(vid)
        rows = []
        for n in menu_items(self.g, category, intent.kind):
            row = f"{n.props['name']} ({euros(n.props['price'])})"
            bad = conflicts(self.g, n.id, allergies)
            if bad and is_unknown(bad):
                row += " [allergens unknown]"
            elif bad:
                row += f" [contains {', '.join(allergen_name(self.g, a) for a in bad)}]"
            rows.append(row)
        label = intent.kind or category
        return f"For {label}s we have: " + "; ".join(rows) + "."

    def _on_describe(self, vid, intent):
        out = []
        for item, _ in intent.items:
            p = self.g.node(item).props
            ings = [self.g.node(e.dst).props["name"] for e in self.g.out(item, "contains")]
            text = f"The {p['name']}: {p['description']}"
            if ings:
                text += f" Ingredients: {', '.join(ings)}."
            found = allergens_of(self.g, item)
            if found:
                text += f" Allergens: {', '.join(allergen_name(self.g, a) for a in sorted(found))}."
            elif has_allergen_data(self.g, item):
                text += " It is free from the major allergens."
            else:
                text += f" I can't tell you its allergens: {NO_INFO}."
            bad = conflicts(self.g, item, self._allergies(vid))
            if bad and is_unknown(bad):
                text += (f" Please note I can't confirm it is safe for your "
                         f"{', '.join(allergy_label(self.g, a) for a in bad)} allergy.")
            elif bad:
                text += f" Please note it is NOT suitable for your {', '.join(allergy_label(self.g, a) for a in bad)} allergy."
            out.append(text)
        return " ".join(out)

    def _on_ask_allergens(self, vid, intent):
        if not intent.items:
            return "Which dish would you like me to check for allergens?"
        out, tail = [], []
        alternative_offered = False
        declared = self._allergies(vid)
        for item, _ in intent.items:
            name = self._name(item)
            found = allergens_of(self.g, item)
            unsafe_for_table = conflicts(self.g, item, declared)
            if unsafe_for_table and not alternative_offered:
                alt = self._recommend(vid, None, self.g.node(item).props["category"])
                alternative_offered = True
                if alt:
                    tail.append(f"The {self._name(alt.item)} is safe for you, if you'd like that instead?")
            if not intent.allergens and declared:  # "is this safe for me?"
                bad = conflicts(self.g, item, declared)
                labels = ", ".join(allergy_label(self.g, a) for a in declared)
                out.append(f"No, {self._conflict_text(item, bad)}, so it is not safe with your {labels} allergy."
                           if bad else f"Yes, the {name} is safe for your {labels} allergy.")
            elif intent.allergens:
                for a in intent.allergens:
                    an = allergen_name(self.g, a)
                    if a in found:
                        out.append(f"Yes, the {name} contains {an} (from {', '.join(found[a])}).")
                    elif has_allergen_data(self.g, item):
                        out.append(f"No, the {name} does not contain {an}.")
                    else:
                        out.append(f"I can't tell whether the {name} contains {an}: {NO_INFO}.")
            elif found:
                out.append(f"The {name} contains: " + ", ".join(
                    f"{allergen_name(self.g, a)} (from {', '.join(s)})" for a, s in sorted(found.items())) + ".")
            elif has_allergen_data(self.g, item):
                out.append(f"The {name} is free from the major allergens.")
            else:
                out.append(f"I can't tell you the allergens in the {name}: {NO_INFO}.")
        return " ".join(out + tail)

    def _on_declare_allergy(self, vid, intent):
        if not intent.allergens:
            return "I'm sorry to hear that. Which allergy should I note for your table?"
        return self._declare(vid, intent.allergens) + " " + stage_prompt(self.g, self._stage(vid))

    def _on_no_allergies(self, vid, intent):
        declared = self._allergies(vid)
        if declared:  # never let "no allergies" erase an allergy someone already declared
            labels = ", ".join(allergy_label(self.g, a) for a in declared)
            return f"Thank you. I'll keep the {labels} allergy on file for your table. " + \
                stage_prompt(self.g, self._stage(vid))
        self._confirm_allergies(vid, "none")
        return "Wonderful, thank you. " + stage_prompt(self.g, self._stage(vid))

    def _on_confirm_allergies(self, vid, intent):
        """Claude heard "no allergies" and the keyword matcher didn't: a table's allergies are never settled on one
        guess, so the waiter asks again."""
        if self.g.node(vid).props["allergy_check"] != "pending":
            return self._on_no_allergies(vid, intent)  # already settled: nothing to ask
        self.g.set_props(vid, allergy_question_open=True)
        return "Just to be sure I have it right: does anyone at the table have any food allergies or intolerances?"

    def _on_recommend(self, vid, intent):
        stage_cat = self.g.node(f"stage:{self._stage(vid)}").props["category"]
        if intent.kind:
            category = "drink"
        else:
            category = intent.category or stage_cat or "drink"
        food = [i for i, _ in intent.items if self.g.node(i).props["category"] in ("starter", "main")]
        target = food[0] if food else self._last_food(vid)
        s = self._recommend(vid, target, category, intent.kind,
                            skip_kinds=("soft",) if category == "drink" and not intent.kind else ())
        if s is None:
            return "I'm afraid I have nothing to suggest there that is safe for your table."
        return self._pitch(s, target)

    def _place(self, vid, items):
        placed, refused = [], []
        allergies = self._allergies(vid)
        pending = self._pending(vid)
        for item, qty in items:
            bad = conflicts(self.g, item, allergies)
            if bad:
                refused.append((item, bad))
                continue
            p = self.g.node(item).props
            lid = f"{vid}:o{len(self.g.out(vid, 'ordered')) + 1:03d}"
            now = self.g.clock()
            self.g.add_node(lid, "order_line", EPISODIC, item=item, qty=qty, unit_price=p["price"],
                            stage=self._stage(vid), turn=self.g.node(vid).props["turns"], ordered_at=now,
                            served_at=now + PREP_MINUTES[p["category"]] * 60)
            self.g.add_edge(vid, "ordered", lid, EPISODIC)
            self.g.add_edge(lid, "of", item, EPISODIC)
            tid = f"{vid}:t{lid.rsplit(':o', 1)[1]}"  # visit-owned, so it is stored away with the visit
            self.g.add_node(tid, "ticket", EPISODIC, visit=vid, line=lid, item=item, qty=qty, status="new",
                            ordered_at=now)
            self.g.add_edge(lid, "ticket", tid, EPISODIC)
            placed.append((item, qty))
            self.g.activate(item)
            if pending and pending.props["outcome"] == "pending":
                sp = self.g.node(pending.props["item"]).props
                if item == pending.props["item"]:
                    self.g.set_props(pending.id, outcome="accepted")
                elif (p["category"], p["kind"]) == (sp["category"], sp["kind"]):
                    self.g.set_props(pending.id, outcome="rejected")  # chose something else instead
        return placed, refused

    def _after_order(self, vid, placed, refused):
        parts = []
        if placed:
            parts.append("Great choice: " + ", ".join(f"{q}x {self._name(i)}" for i, q in placed) + ".")
        for item, bad in refused:
            names = ", ".join(allergy_label(self.g, a) for a in bad)
            parts.append(f"I'm sorry, {self._conflict_text(item, bad)}, so I can't serve it with your {names} allergy.")
            cat = self.g.node(item).props["category"]
            alt = self._recommend(vid, None, cat)
            if alt:
                parts.append(f"May I suggest the {self._name(alt.item)} instead?")
            return " ".join(parts)
        changed = False
        for item, _ in placed:
            changed |= self._advance_after(vid, self.g.node(item).props["category"])
        mains = [i for i, _ in placed if self.g.node(i).props["category"] == "main"]
        already = {r.props["for_item"] for r in self._recs(vid)}
        if mains and mains[0] not in already:
            s = self._recommend(vid, mains[0], "drink", skip_kinds=("soft",))
            if s:
                parts.append(self._pitch(s, mains[0]))
                return " ".join(parts)
        stage_cat = self.g.node(f"stage:{self._stage(vid)}").props["category"]
        served = {self.g.node(l.props["item"]).props["category"] for l in self._ordered_lines(vid)}
        prompt_next = changed or (stage_cat and stage_cat not in served)
        if self._stage(vid) == "DESSERT" and self._main_in_progress(vid):
            parts.append("I'll have that out to you shortly.")  # dessert is offered after the main course
        else:
            parts.append(stage_prompt(self.g, self._stage(vid)) if prompt_next else "Anything else?")
        return " ".join(parts)

    def _on_order(self, vid, intent):
        return self._after_order(vid, *self._place(vid, intent.items))

    def _on_accept(self, vid, intent):
        pending = self._pending(vid)
        if not pending and self.g.node(vid).props.get("allergy_question_open"):
            return "Of course. Which allergy or intolerance should I note for your table?"
        if pending:
            return self._after_order(vid, *self._place(vid, [(pending.props["item"], 1)]))
        stage = self._stage(vid)
        if stage == "BILL":
            return self._on_ask_bill(vid, intent)
        if self.g.node(f"stage:{stage}").props["category"]:
            return self._on_ask_menu(vid, intent)
        return "Lovely! " + stage_prompt(self.g, stage)

    def _on_reject(self, vid, intent):
        pending = self._pending(vid)
        if not pending and self.g.node(vid).props.get("allergy_question_open"):
            return self._on_no_allergies(vid, intent)
        if not pending:
            return self._on_skip(vid, intent)
        self.g.set_props(pending.id, outcome="rejected")
        target = pending.props["for_item"]
        if target is None:  # an unprompted suggestion: don't push, let them choose
            return "Of course, take your time."
        declined = [r for r in self._recs(vid) if r.props["for_item"] == target and r.props["outcome"] == "rejected"]
        p = self.g.node(pending.props["item"]).props
        alt = self._recommend(vid, target, p["category"], p["kind"]) if len(declined) < 2 else None
        if alt:  # one alternative at most, like a real waiter
            return "No problem. " + self._pitch(alt, target)
        if self._stage(vid) == "DESSERT" and self._main_in_progress(vid):
            return "No problem at all. Your food will be with you shortly."
        return "No problem. " + stage_prompt(self.g, self._stage(vid))

    def _on_skip(self, vid, intent):
        if self.g.node(vid).props.get("allergy_question_open"):
            return self._on_no_allergies(vid, intent)
        self._expire_pending(vid)
        order = stage_order(self.g)
        stage = self._stage(vid)
        if stage == "BILL":
            return self._on_ask_bill(vid, intent)
        self.g.set_props(vid, stage=order[order.index(stage) + 1])
        return "Of course. " + stage_prompt(self.g, self._stage(vid))

    def _on_feedback(self, vid, intent):
        food = [i for i, _ in intent.items if self.g.node(i).props["category"] in ("starter", "main", "dessert")]
        eaten = [l.props["item"] for l in self._ordered_lines(vid)
                 if self.g.node(l.props["item"]).props["category"] != "drink"]
        dish = food[0] if food else (eaten[-1] if eaten else None)  # most recent dish
        sentiment = intent.sentiment or "neutral"  # unclear feedback is neither praise nor a complaint
        n = len(self.g.out(vid, "gave_feedback")) + 1
        fid = f"{vid}:f{n:03d}"
        self.g.add_node(fid, "feedback", EPISODIC, sentiment=sentiment, item=dish, text=intent.text)
        self.g.add_edge(vid, "gave_feedback", fid, EPISODIC)
        if dish:
            self.g.add_edge(fid, "about", dish, EPISODIC)
        name = f"the {self._name(dish)}" if dish else "everything"
        if sentiment == "negative":
            self.g.set_props(vid, needs_staff=True, staff_reason=f"unhappy with {name}: {intent.text}")
            return (f"I'm so sorry {name} isn't right. I'll let the kitchen know straight away, "
                    "and our manager will come over to make it right.")
        if sentiment == "neutral":
            return f"Thank you for letting me know about {name}. I'll pass that on to the kitchen."
        return f"Wonderful, I'm so glad you're enjoying {name}! I'll pass that on to the chef."

    def _call_staff(self, vid, text):
        self.g.set_props(vid, needs_staff=True, staff_reason=f"asked for a person: {text}")

    def _on_call_staff(self, vid, intent):
        self._call_staff(vid, intent.text)
        return "Of course, a member of our team is on the way to your table."

    def _on_ask_bill(self, vid, intent):
        self._expire_pending(vid)
        self.g.set_props(vid, stage="BILL", bill_presented=True)
        return self._bill_text(vid) + "\nHow would you like to pay?"

    def _on_pay(self, vid, intent):
        text = "" if self.g.node(vid).props.get("bill_presented") else self._bill_text(vid) + "\n"
        self._expire_pending(vid)
        total = self.bill(vid)["total"]
        self.g.set_props(vid, status="closed", stage="PAID", outcome="paid", paid_total=total,
                         closed_at=self.g.clock())
        consolidation.consolidate(self.g, vid)
        return text + f"Payment of {euros(total)} received. " + stage_prompt(self.g, "PAID")
