"""Hygiene: is what the brain knows still sound? A read-only report, never a repair.

``verify`` checks that a brain's files are intact; this checks what they hold. Each finding names its subject and the
evidence behind it, and nothing is changed: fixing is a person's call (or a pack edit, or an admin route).

- ``learning_starved``: of the check suggestions settled or lapsed in closed episodes, too few taught anything (the
  rest lapsed). A brain that is never told outcomes never improves; ``evals/learning.py`` shows it then stays on its
  priors.
- ``thin_evidence_flip``: learning changes which candidate a FACT ranking puts first (the FACT synapses from one
  neuron by one relation, as a pack's priors are), and a LEARNED synapse behind the change was taught by fewer than
  ``LONG_TERM_EPISODES`` distinct episodes.
- ``contested``: a LEARNED synapse taught at least ``CONTESTED`` episodes in each direction: the lesson disagrees with
  itself.
- ``faded``: a LEARNED synapse whose weight decayed below ``FADED`` and isn't long-term: noise a compaction keeps.
- ``stale_episode``: an episode open for more than ``max_open_days``: its pending suggestion will never teach, and its
  commitments still count for constraints.
- ``orphan``: a FACT or LEARNED neuron no synapse touches, outside the types that stand alone by design (rules,
  manifests, counters).

``report(graph)`` returns ``{"ok", "findings", "learning"}``; ``learning`` holds the outcome counts behind the first
check, so a console can chart them. ``python -m neurons.maintain hygiene --brain DIR`` runs it read-only.
"""

from collections import defaultdict

from .episodes import CONSTRAINT, COUNTER, EPISODE, SIGNAL
from .graph import EPISODIC, FACT, LEARNED, LONG_TERM_AT, LONG_TERM_EPISODES

STARVED_SHARE = 0.2     # below this share of outcomes that taught something, learning is starved
STARVED_MIN = 10        # suggestions needed before starvation is judged
CONTESTED = 2           # episodes in each direction that make a lesson contested
FADED = 0.01            # |effective weight| below which a learned synapse is noise
MAX_OPEN_DAYS = 7.0
STANDALONE = {CONSTRAINT, SIGNAL, "pack_manifest", "pack"}


def _finding(kind, subject, detail, severity="warn", **evidence):
    return {"kind": kind, "severity": severity, "subject": subject, "detail": detail, "evidence": evidence}


def _learning(graph):
    counts = {"accepted": 0, "rejected": 0, "lapsed": 0, "pending": 0}
    for node in graph.nodes.values():
        if node.type != EPISODE or node.layer != EPISODIC:
            continue
        for suggestion in node.props.get("suggestions", []):
            outcome = suggestion.get("outcome")
            counts[outcome if outcome in counts else "pending"] += 1
    settled = counts["accepted"] + counts["rejected"] + counts["lapsed"]
    taught = counts["accepted"] + counts["rejected"]
    return dict(counts, settled=settled, taught_share=round(taught / settled, 3) if settled else None)


def _flips(graph):
    """FACT rankings (one source, one relation) whose first candidate learning changes, on thin evidence."""
    groups = defaultdict(dict)
    for (src, rel, dst, layer), edge in graph.edges.items():
        if layer == FACT:
            groups[(src, rel)][dst] = edge.weight
    out = []
    for (src, rel), facts in sorted(groups.items()):
        if len(facts) < 2:
            continue
        learned = {dst: graph.effective_weight(src, rel, dst, LEARNED) for dst in facts}
        by_fact = max(sorted(facts), key=lambda d: facts[d])
        by_both = max(sorted(facts), key=lambda d: facts[d] + learned[d])
        if by_fact == by_both:
            continue
        thin = []
        for dst in (by_fact, by_both):
            if learned[dst] == 0.0:
                continue
            evidence = graph.evidence(src, rel, dst)
            episodes = evidence["+" if learned[dst] > 0 else "-"] if evidence else 0
            if episodes < LONG_TERM_EPISODES:
                thin.append({"dst": dst, "learned": round(learned[dst], 4), "evidence": evidence})
        if thin:
            out.append(_finding("thin_evidence_flip", f"{src} -{rel}->",
                                f"learning puts {by_both} first where the facts put {by_fact}, taught by fewer than "
                                f"{LONG_TERM_EPISODES} episodes",
                                fact_first=by_fact, learned_first=by_both, learned=thin))
    return out


def report(graph, max_open_days=MAX_OPEN_DAYS, standalone=STANDALONE):
    """The brain's hygiene findings (see the module). Reads only; holds the brain's lock while it reads."""
    findings = []
    with graph.lock:
        learning = _learning(graph)
        if learning["settled"] >= STARVED_MIN and (learning["taught_share"] or 0.0) < STARVED_SHARE:
            findings.append(_finding(
                "learning_starved", "suggestions",
                f"only {learning['taught_share']:.0%} of {learning['settled']} settled suggestions taught anything; "
                f"the rest lapsed, so the brain stays on its priors", accepted=learning["accepted"],
                rejected=learning["rejected"], lapsed=learning["lapsed"]))
        findings.extend(_flips(graph))
        for (src, rel, dst, layer), edge in sorted(graph.edges.items()):
            if layer != LEARNED:
                continue
            evidence = edge.evidence or {}
            if evidence.get("+", 0) >= CONTESTED and evidence.get("-", 0) >= CONTESTED:
                findings.append(_finding("contested", f"{src} -{rel}-> {dst}",
                                         f"taught both ways: +{evidence['+']} / -{evidence['-']} episodes",
                                         evidence=dict(evidence), weight=edge.weight))
            effective = graph.effective_weight(src, rel, dst, LEARNED)
            if abs(effective) < FADED and abs(edge.peak) < LONG_TERM_AT:
                findings.append(_finding("faded", f"{src} -{rel}-> {dst}",
                                         f"decayed to {effective:.4f}; noise until it is taught again",
                                         severity="info", stored=edge.weight))
        now = graph.clock()
        touched = set()
        for (src, _, dst, _) in graph.edges:
            touched.update((src, dst))
        for nid, node in sorted(graph.nodes.items()):
            if node.type == EPISODE and node.layer == EPISODIC and node.props.get("status") == "open":
                days = (now - (node.props.get("opened_at") or now)) / 86400
                if days > max_open_days:
                    findings.append(_finding("stale_episode", nid, f"open for {days:.0f} days; its pending "
                                             f"suggestion will never teach", days=round(days, 1),
                                             pending=node.props.get("pending_suggestion")))
            elif node.layer in (FACT, LEARNED) and nid not in touched and node.type not in standalone \
                    and nid != COUNTER and not nid.startswith("pack:"):
                findings.append(_finding("orphan", nid, f"a {node.layer} {node.type!r} neuron no synapse touches",
                                         severity="info"))
    return {"ok": not any(f["severity"] == "warn" for f in findings), "findings": findings, "learning": learning}
