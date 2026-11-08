"""Memory orchestrator: the brain's awareness of its own knowledge.

Like sleep for a real brain, it runs periodically (``cycle``) and decides what
stays in active memory:

1. Consolidate any paid visit that was never learned from (e.g. a crash right after payment).
2. Store away: closed, consolidated visits unused for ``archive_visits_after_days`` move
   from active memory to cold storage. They come back on demand with ``recall``.
3. Prune: learned synapses that have faded to almost nothing and haven't fired for
   ``prune_unused_days`` are deleted ("use it or lose it").
4. Forget: archived visits older than ``forget_archived_after_days`` are deleted
   (transcripts are personal data). ``forget_visit`` does it on request.
5. Persist neuron activity, and compact the log so removed data leaves the disk.

Curated facts (menu, ingredients, allergens) are never stored away or pruned
automatically: they're the source of truth for safety. Dormant facts are only
*reported*, so staff can decide.

``awareness()`` is the brain's report on itself: what's active, what's fading,
what's dormant, what's stored away, and what needs a human.
"""

from dataclasses import asdict, dataclass

from .consolidation import consolidate
from .graph import EPISODIC, FACT, LEARNED, edge_key
from .restaurant import menu_items
from .store import ColdStorage, compact

DAY = 86400.0


@dataclass
class Policy:
    archive_visits_after_days: float = 1.0
    forget_archived_after_days: float = 90.0
    prune_below: float = 0.05
    prune_unused_days: float = 60.0
    dormant_fact_days: float = 30.0
    compact_after_events: int = 5000
    abandon_after_minutes: float = 240.0  # an open visit quiet this long is abandoned: closed and learned from


class Orchestrator:
    def __init__(self, waiter, policy=None):
        self.w = waiter
        self.g = waiter.g
        self.policy = policy or Policy()
        self.cold = ColdStorage(self.g.directory) if self.g.directory else None
        self.last_cycle = None

    # --------------------------------------------------------------- helpers

    def _visit_ids(self, vid):
        """The visit and every neuron that belongs to it (utterances, orders, suggestions, feedback)."""
        return [vid] + sorted(n for n in self.g.nodes if n.startswith(vid + ":"))

    def _last_touched(self, vid):
        v = self.g.node(vid).props
        return max(v.get("closed_at") or 0, self.g.last_used(vid) or 0)

    # ------------------------------------------------------------------ cycle

    def cycle(self):
        """One pass of memory housekeeping. Returns what it did."""
        p, now = self.policy, self.g.clock()
        done = {"at": now, "abandoned": [], "consolidated": [], "archived": [], "pruned": [], "forgotten": [],
                "compacted": False}
        with self.g.lock:
            for v in self.g.find(type="visit", status="open"):
                if self.w.quiet_minutes(v.id) >= p.abandon_after_minutes:
                    self.w.abandon_visit(v.id)  # the party left; the visit teaches what it can
                    done["abandoned"].append(v.id)

            for v in self.g.find(type="visit", status="closed"):
                if not v.props.get("consolidated"):
                    consolidate(self.g, v.id)
                    done["consolidated"].append(v.id)

            if self.cold:
                for v in self.g.find(type="visit", status="closed"):
                    if v.props.get("consolidated") and now - self._last_touched(v.id) >= p.archive_visits_after_days * DAY:
                        self.store_away(v.id)
                        done["archived"].append(v.id)

            for e in [e for e in self.g.edges.values() if e.layer == LEARNED]:
                key = edge_key(e.src, e.rel, e.dst, e.layer)
                weight = self.g.effective_weight(e.src, e.rel, e.dst)
                last = max(e.updated_at, self.g.last_used(key) or 0)
                if abs(weight) < p.prune_below and now - last >= p.prune_unused_days * DAY:
                    self.g.delete_edge(e.src, e.rel, e.dst, e.layer)
                    done["pruned"].append(key)

            if self.cold:
                for key in self.cold.keys():
                    stored = self.cold.get(key)
                    if now - stored["archived_at"] >= p.forget_archived_after_days * DAY:
                        self.cold.delete(key)
                        done["forgotten"].append(key)

            self.g.flush_activity()
            removed = done["archived"] or done["pruned"] or done["forgotten"]
            log = self.g.log
            if self.g.directory and log is not None and (removed or log.count >= p.compact_after_events):
                compact(self.g, self.g.directory)
                done["compacted"] = True
        self.last_cycle = done
        return done

    # --------------------------------------------------------- memory moves

    def store_away(self, vid):
        """Move a closed visit from active memory to cold storage."""
        with self.g.lock:
            v = self.g.node(vid)
            if v is None or v.type != "visit":
                raise KeyError(vid)
            if v.props["status"] != "closed" or not v.props.get("consolidated"):
                raise ValueError(f"{vid} is still in service or not yet learned from")
            if self.cold is None:
                raise RuntimeError("this brain has no disk, so no cold storage")
            ids = self._visit_ids(vid)
            self.cold.put(vid, dict(self.g.subgraph(ids), archived_at=self.g.clock()))  # stored first...
            self.g.archive(ids)                                                        # ...then let go

    def recall(self, vid):
        """Bring a stored-away visit back into active memory."""
        with self.g.lock:
            if self.g.node(vid):
                return False
            stored = self.cold.get(vid) if self.cold else None
            if stored is None:
                raise KeyError(vid)
            self.g.restore(stored["nodes"], stored["edges"])
            self.cold.delete(vid)
            self.g.activate(vid)  # recalled = used now, so it isn't stored away again straight away
            return True

    def forget_visit(self, vid):
        """Erase a visit and everything said in it, from memory and from disk.
        What was learned from it (anonymous weights) is kept."""
        with self.g.lock:
            v = self.g.node(vid)
            if v is not None and v.type != "visit":  # an episode opened through the API is not the waiter's to erase
                raise KeyError(vid)
            if v is not None:
                if v.props["status"] != "closed":
                    raise ValueError(f"{vid} is still in service")
                if not v.props.get("consolidated"):
                    consolidate(self.g, vid)
                for nid in reversed(self._visit_ids(vid)):  # children first, the visit last
                    self.g.delete_node(nid, cascade=True)
            elif not (self.cold and self.cold.delete(vid)):
                raise KeyError(vid)
            if self.cold:
                self.cold.delete(vid)
            if self.g.directory and self.g.log is not None:
                compact(self.g, self.g.directory)  # gone from the log and snapshot too
            return True

    def lookup(self, node_id):
        """Find a neuron in active memory or cold storage: (tier, data) or (None, None)."""
        n = self.g.node(node_id)
        if n is not None:
            return "active", n
        key = self.cold.find(node_id) if self.cold else None
        if key:
            for stored in self.cold.get(key)["nodes"]:
                if stored["id"] == node_id:
                    return "cold", stored
        return None, None

    # -------------------------------------------------------------- awareness

    def awareness(self):
        """The brain's report on its own knowledge."""
        p, now, g = self.policy, self.g.clock(), self.g
        with g.lock:
            learned = [(edge_key(e.src, e.rel, e.dst, e.layer), round(g.effective_weight(e.src, e.rel, e.dst), 3))
                       for e in g.edges.values() if e.layer == LEARNED]
            dormant = []
            for item in menu_items(g):
                since = g.last_used(item.id) or item.created_at
                if now - since >= p.dormant_fact_days * DAY:
                    dormant.append({"item": item.id, "name": item.props["name"],
                                    "idle_days": round((now - since) / DAY, 1)})
            open_visits = g.find(type="visit", status="open")
            busiest = sorted(g.activity.items(), key=lambda kv: -kv[1][1])[:5]
            return {
                "at": now,
                "active_memory": g.stats(),
                "stored_away": {"visits": len(self.cold.keys()) if self.cold else 0},
                "log_events_since_snapshot": g.log.count if g.log is not None else None,
                "most_active": [{"neuron": k, "uses": u, "idle_minutes": round((now - t) / 60, 1)}
                                for k, (t, u) in busiest],
                "strongest_synapses": sorted(learned, key=lambda x: -x[1])[:5],
                "fading_synapses": sorted([x for x in learned if abs(x[1]) < 0.1], key=lambda x: abs(x[1]))[:10],
                "dormant_menu_items": dormant,
                "open_visits": len(open_visits),
                "needs_attention": [{"visit": v.id, "table": v.props["table"],
                                     "why": v.props.get("staff_reason") or "allergies not confirmed"}
                                    for v in open_visits
                                    if v.props.get("needs_staff") or (v.props["allergy_check"] == "pending"
                                                                      and v.props.get("allergy_reminded"))],
                "policy": asdict(p),
                "last_cycle": self.last_cycle,
            }


__all__ = ["Orchestrator", "Policy", "EPISODIC", "FACT"]


def main():
    import argparse
    import json

    from .store import open_brain
    from .waiter import Waiter

    ap = argparse.ArgumentParser(description="Run the memory orchestrator on a brain, or show its awareness report")
    ap.add_argument("--brain", default="brain")
    ap.add_argument("--cycle", action="store_true", help="run one housekeeping cycle before reporting")
    args = ap.parse_args()
    waiter = Waiter(open_brain(args.brain))
    orch = Orchestrator(waiter)
    if args.cycle:
        print(json.dumps(orch.cycle(), indent=2))
    print(json.dumps(orch.awareness(), indent=2, default=str))
    waiter.g.log.close()


if __name__ == "__main__":
    main()
