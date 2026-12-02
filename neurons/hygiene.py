"""Hygiene: is what the brain knows still sound? A read-only report, never a repair.

``verify`` checks that a brain's files are intact; this checks what they hold. Each finding names its subject and the
evidence behind it, and nothing is changed: fixing is a person's call (or a pack edit, or an admin route).

- ``learning_starved``: of the check suggestions settled or lapsed in closed episodes, too few taught anything (the
  rest lapsed). A brain that is never told outcomes never improves; ``evals/learning.py`` shows it then stays on its
  priors.
- ``thin_evidence_flip``: learning changes which candidate a FACT ranking puts first (the FACT synapses from one
  neuron by one relation, as a pack's priors are), and the change does not survive dropping every LEARNED synapse taught by fewer than
  ``LONG_TERM_EPISODES`` distinct episodes.
- ``contested``: a LEARNED synapse taught at least ``CONTESTED`` episodes in each direction: the lesson disagrees with
  itself.
- ``faded``: a LEARNED synapse whose weight decayed below ``FADED`` and isn't long-term: noise a compaction keeps.
- ``stale_episode``: an episode open for more than ``max_open_days``: its pending suggestion will never teach, and its
  commitments still count for constraints.
- ``orphan``: a FACT or LEARNED neuron no synapse touches, outside the types that stand alone by design (rules,
  manifests, counters).

With the brain's MCP journal (``journal=``), the tools are judged too, as the routing strength of each tool-neuron:

- ``unused_tool``: offered in at least ``UNUSED_SESSIONS`` sessions (``initialize`` lines) and never called: a pruning
  candidate, since every tool offered makes the model's choice harder.
- ``failing_tool``: at least ``FAILING_MIN`` calls and more than ``FAILING_SHARE`` of them errors, vetoes not counted
  (a veto is the tool working): its contract or description misleads the model.

Lessons, the knowledge a repo brain keeps under the subject ``repo`` (``examples/repo_brain/learn.py``), are listed
under ``"lessons"`` and judged too:

- ``stale_lesson``: a published lesson proven at a commit other than ``head`` (when ``head=`` is given; ``info``), or
  expired or expiring within ``EXPIRING_DAYS`` (``warn``): ``learn recheck`` proves it again or revokes it.
- ``unproven_candidate``: a lesson observed and never published (its check did not hold): ``info``.

``report(graph)`` returns ``{"ok", "findings", "learning", "lessons"}``, plus ``"tools"`` with a journal; ``learning`` holds the outcome counts behind the first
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
UNUSED_SESSIONS = 10
FAILING_MIN = 10
FAILING_SHARE = 0.5
LESSON_SUBJECT = "repo"
EXPIRING_DAYS = 7.0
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
        thin, sound = [], {}
        for dst in sorted(facts):
            if learned[dst] == 0.0:
                continue
            evidence = graph.evidence(src, rel, dst)
            episodes = evidence["+" if learned[dst] > 0 else "-"] if evidence else 0
            if episodes < LONG_TERM_EPISODES:
                thin.append({"dst": dst, "learned": round(learned[dst], 4), "evidence": evidence})
            else:
                sound[dst] = learned[dst]
        by_sound = max(sorted(facts), key=lambda d: facts[d] + sound.get(d, 0.0))
        if thin and by_sound != by_both:  # the flip needs the thinly taught weights: it may be noise
            out.append(_finding("thin_evidence_flip", f"{src} -{rel}->",
                                f"learning puts {by_both} first where the facts put {by_fact}, taught by fewer than "
                                f"{LONG_TERM_EPISODES} episodes",
                                fact_first=by_fact, learned_first=by_both, learned=thin))
    return out


def tool_usage(journal):
    """Per tool, from an MCP journal: sessions it was offered in, calls, errors by code, last call. Unreadable lines
    are skipped."""
    import json
    usage, sessions = {}, 0
    try:
        with open(journal, encoding="utf-8") as f:
            lines = f.readlines()
    except OSError:
        return {"sessions": 0, "tools": {}}
    for line in lines:
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        if entry.get("tool") == "initialize":
            sessions += 1
            for name in (entry.get("result") or {}).get("tools", []):
                usage.setdefault(name, {"offered": 0, "calls": 0, "errors": {}, "last": None})["offered"] += 1
            continue
        name = entry.get("tool")
        if not isinstance(name, str):
            continue
        tool = usage.setdefault(name, {"offered": 0, "calls": 0, "errors": {}, "last": None})
        tool["calls"] += 1
        tool["last"] = entry.get("ts")
        if not entry.get("ok"):
            code = (entry.get("error") or {}).get("code", "error")
            tool["errors"][code] = tool["errors"].get(code, 0) + 1
    return {"sessions": sessions, "tools": dict(sorted(usage.items()))}


def _tool_findings(usage):
    out = []
    for name, tool in usage["tools"].items():
        if tool["offered"] >= UNUSED_SESSIONS and tool["calls"] == 0:
            out.append(_finding("unused_tool", name, f"offered in {tool['offered']} sessions and never called: a "
                                f"pruning candidate", severity="info", offered=tool["offered"]))
        failures = sum(n for code, n in tool["errors"].items() if code != "vetoed")
        judged = tool["calls"] - tool["errors"].get("vetoed", 0)
        if judged >= FAILING_MIN and failures / judged > FAILING_SHARE:
            out.append(_finding("failing_tool", name, f"{failures} of {judged} calls failed: its contract or "
                                f"description misleads", severity="info", errors=dict(tool["errors"])))
    return out


def _lessons(graph, head=None, subject=LESSON_SUBJECT):
    """Every knowledge item kept under ``subject``, newest first, and the findings about them."""
    from .knowledge import REGISTRY
    node = graph.node(REGISTRY)
    items = (node.props.get("items") or {}).values() if node is not None else ()
    now, lessons, findings = graph.clock(), [], []
    for item in items:
        if item.get("subject") != subject:
            continue
        event, approval = item["event"], item.get("approval") or {}
        claim, value = event["claim"], event["claim"].get("value")
        value = value if isinstance(value, dict) else {"text": value}
        state, valid_until = item["state"], approval.get("valid_until")
        if state == "published" and valid_until is not None and now >= valid_until:
            state = "expired"
        lesson = {"id": item["id"], "key": claim["key"], "text": value.get("text"), "check": value.get("check"),
                  "expect": value.get("expect"), "revision": event["source"].get("revision"),
                  "observed_at": event["observed_at"], "valid_until": valid_until, "state": state, "stale": []}
        if item["state"] == "published":
            if valid_until is not None and valid_until - now < EXPIRING_DAYS * 86400:
                days = (valid_until - now) / 86400
                lesson["stale"].append("expired" if days <= 0 else "expiring")
                findings.append(_finding("stale_lesson", lesson["key"], "expired" if days <= 0 else
                                         f"expires in {days:.1f} days; recheck proves it again or revokes it",
                                         id=item["id"], valid_until=valid_until))
            if head and lesson["revision"] != head:
                lesson["stale"].append("moved")
                findings.append(_finding("stale_lesson", lesson["key"], f"proven at {str(lesson['revision'])[:7]}, "
                                         f"HEAD is {head[:7]}; recheck proves it again or revokes it", severity="info",
                                         id=item["id"], revision=lesson["revision"], head=head))
        elif item["state"] == "candidate":
            findings.append(_finding("unproven_candidate", lesson["key"], "observed but never published: its check "
                                     "did not hold", severity="info", id=item["id"], revision=lesson["revision"]))
        lessons.append(lesson)
    lessons.sort(key=lambda lesson: (lesson["key"], -lesson["observed_at"]))
    return lessons, findings


def report(graph, max_open_days=MAX_OPEN_DAYS, standalone=STANDALONE, journal=None, head=None):
    """The brain's hygiene findings (see the module). Reads only; holds the brain's lock while it reads. ``head``, the
    repository's current commit, lets a lesson proven elsewhere be found stale."""
    findings = []
    with graph.lock:
        lessons, lesson_findings = _lessons(graph, head)
        findings.extend(lesson_findings)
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
    out = {"learning": learning, "lessons": lessons}
    if journal is not None:
        out["tools"] = tool_usage(journal)
        findings.extend(_tool_findings(out["tools"]))
    return dict(out, ok=not any(f["severity"] == "warn" for f in findings), findings=findings)
