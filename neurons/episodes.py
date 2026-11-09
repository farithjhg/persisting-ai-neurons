"""Episodes: a use case's declared constraints and learning signals, and the episode API over them.

A constraint and a signal are FACT neurons, so they are curated data, logged, snapshotted and never learned.

- A constraint (shape ``path_hits_record``, or ``path`` with ``expect: absent``) vetoes an item when a path from it,
  along any of its declared relation sequences, ends at a neuron that a record of the declared kind in the same
  episode mentions. The evaluator follows FACT synapses only: learned or episodic weights can never decide, add or
  lift a veto.
- All seven kinds of ``constraint/v1`` are evaluated (docs/CONSTRAINT_CONTRACT.md): ``path`` (absent, present,
  all_in), ``path_hits_record``, ``membership``, ``compare``, ``count``, ``required``, and ``scope``.
  ``constraints`` reports ``enforced: True`` for each fully-specified rule.
- Both are named by their neuron id: ``"constraint:<name>"`` / ``"signal:<name>"``; the prefix is added when the id
  given lacks it. Declaring again under the same id replaces the rule.
- A signal says what an outcome teaches. ``accepted`` and ``rejected`` reinforce ``suggestion.for -relation->
  suggestion.item``; ``committed`` reinforces ``src -relation-> item`` for every commitment kept; ``co_committed``
  reinforces ``a -relation-> b`` for every ordered pair of kept commitments (b committed at or after a), optionally
  filtered by ``src_where``/``dst_where`` on the neurons' props; ``recorded`` reinforces ``src -relation-> m`` for
  every existing neuron ``m`` mentioned by a record of kind ``record`` whose data matches ``where``.

Standard library only; the brain knows nothing about the use case.
"""

import copy
import json
import math
import re
from numbers import Real

from .graph import EPISODIC, FACT, LEARNED
from .privacy import mask

CONSTRAINT = "constraint"
SIGNAL = "signal"
PACK_MANIFEST = "neurons_pack"  # neurons.pack's manifests (its MANIFEST_TYPE)
PATH_HITS_RECORD = "path_hits_record"
PATH = "path"
SHAPES = (PATH_HITS_RECORD, PATH, "membership", "compare", "count", "required", "scope")  # constraint/v1's kinds
EXPECTS = ("absent", "present", "all_in")  # of a `path` rule
MOMENTS = ("suggest", "act", "recheck")
ON_FAIL = ("handover", "refuse", "refuse_with_alternative", "cancel", "confirm", "drop", "flag")
OWNER = re.compile(r"(usecase|tenant):\S+")  # usecase:<name> or tenant:<id>
RESERVED = ("enforced", "type", "layer", "self", "")  # the listing's key, the graph call's own names, the empty name
SIGNAL_ON = ("accepted", "rejected", "committed", "co_committed", "recorded")
SIGNAL_FILTERS = ("src_where", "dst_where", "record", "where")  # optional signal fields, listed only when declared
EPISODE = "episode"
COUNTER = "episodes:counter"  # an EPISODIC neuron holding the next number per kind, so ids are never reused
OUTCOMES = ("accepted", "rejected", "lapsed")
LIST_LIMIT = 200


def _name(value, what):
    if not isinstance(value, str) or not value:
        raise ValueError(f"{what} must be a non-empty string, got {value!r}")
    return value


def _neuron(graph, id, type):
    """The neuron id for a declaration, refusing one that would land on a neuron of another kind."""
    _name(id, f"{type} id")
    nid = id if id.startswith(f"{type}:") else f"{type}:{id}"
    if nid == f"{type}:":
        raise ValueError(f"{type} id must name something after the prefix, got {id!r}")
    existing = graph.node(nid)
    if existing is not None and (existing.type, existing.layer) != (type, FACT):
        raise ValueError(f"{nid!r} already exists as a {existing.layer} {existing.type!r} neuron")
    return nid


def _relations(paths):
    if isinstance(paths, (str, bytes)) or not isinstance(paths, (list, tuple)) or not paths:
        raise ValueError(f"paths must be a non-empty list of relation lists, got {paths!r}")
    rels = []
    for path in paths:
        if isinstance(path, (str, bytes)) or not isinstance(path, (list, tuple)) or not path:
            raise ValueError(f"each path must be a non-empty list of relations, got {path!r}")
        rels.append([_name(r, "relation") for r in path])
    return rels


def _on_fail(value):
    if isinstance(value, str):
        if value not in ON_FAIL:
            raise ValueError(f"on_fail must be one of {ON_FAIL}, got {value!r}")
        return value
    if not isinstance(value, dict) or not value:
        raise ValueError(f"on_fail must be an outcome or a non-empty map from moment to outcome, got {value!r}")
    for moment, outcome in value.items():
        if moment not in MOMENTS:
            raise ValueError(f"on_fail moments are {MOMENTS}, got {moment!r}")
        if outcome not in ON_FAIL:
            raise ValueError(f"on_fail outcomes are {ON_FAIL}, got {outcome!r} for {moment}")
    return value


def _rule(shape, paths, record, fields):
    """The props a ``declare_constraint`` call stores, validated; ``fields`` whose value is None count as absent."""
    if shape is None:
        shape = PATH_HITS_RECORD
    if not isinstance(shape, str) or shape not in SHAPES:
        raise ValueError(f"shape must be one of {SHAPES}, got {shape!r}")
    fields = {k: v for k, v in fields.items() if v is not None}
    for key in RESERVED:
        if key in fields:
            raise ValueError(f"a rule's field can't be named {key!r}")
    props = {"shape": shape}
    if shape in (PATH_HITS_RECORD, PATH):
        props["paths"] = _relations(paths)
        if shape == PATH:
            expect = fields.get("expect")
            if expect not in EXPECTS:
                raise ValueError(f"a path rule's expect must be one of {EXPECTS}, got {expect!r}")
        elif "expect" in fields:
            raise ValueError(f"{PATH_HITS_RECORD} takes no expect: it is {PATH} with expect 'absent'")
        if record is not None or shape == PATH_HITS_RECORD or fields.get("expect") == "absent":
            _name(record, "record kind")
            props["record"] = record
    elif paths is not None or record is not None:
        raise ValueError(f"a {shape} rule takes no paths or record")
    if "engine" in fields:
        _name(fields["engine"], "engine")
    if "owner" in fields:
        if not isinstance(fields["owner"], str) or not OWNER.fullmatch(fields["owner"]):
            raise ValueError(f"owner must be usecase:<name> or tenant:<id>, got {fields['owner']!r}")
    if "on_fail" in fields:
        _on_fail(fields["on_fail"])
    props.update(fields)
    _storable(props, "a constraint's fields")
    return json.loads(json.dumps(props))  # stored in its JSON form (tuples become lists), as a replay gives it back


def _enforced_by(props):
    """Whether this engine evaluates a rule with these props."""
    shape = props["shape"]
    if shape == PATH_HITS_RECORD:
        return True
    if shape == PATH:
        expect = props.get("expect")
        if expect == "absent":
            return "record" in props or isinstance(props.get("against"), (str, list))
        if expect in ("present", "all_in"):
            return "record" in props or isinstance(props.get("against"), (str, list)) or (
                expect == "present" and props.get("engine") == "constraint/v1" and "against" not in props
            )
        return False
    if shape == "membership":
        return (isinstance(props.get("values"), str) and isinstance(props.get("allowed"), list)
                and props.get("expect") in ("in", "not_in"))
    if shape == "compare":
        return ("left" in props and "right" in props
                and props.get("op") in ("=", "==", "!=", "≠", "<", "<=", "≤", ">", ">=", "≥"))
    if shape == "count":
        has_bound = any(isinstance(props.get(k), int) and not isinstance(props.get(k), bool) for k in ("min", "max"))
        return isinstance(props.get("set"), (str, list)) and has_bound
    if shape == "required":
        return isinstance(props.get("ref"), str) and bool(props["ref"])
    if shape == "scope":
        return (isinstance(props.get("a"), str) and isinstance(props.get("b"), str)
                and isinstance(props.get("keys"), list) and bool(props["keys"])
                and all(isinstance(k, str) and k for k in props["keys"]))
    return False


def declare_constraint(graph, id, paths=None, record=None, *, shape=None, **fields):
    """Declare (or redeclare) a constraint; returns its neuron id.

    Without ``shape``, or with ``shape="path_hits_record"``, this is 0.2.0's call: ``paths`` (a list of relation
    lists) and ``record`` (the kind whose mentions end a forbidden path). ``shape="path"`` takes ``expect`` (``absent``,
    ``present`` or ``all_in``) and ``paths``, and ``record`` for ``absent``; the other kinds of ``constraint/v1`` take
    their own fields. ``engine`` (a string), ``owner`` (``usecase:<name>`` or ``tenant:<id>``) and ``on_fail`` (one
    outcome, or a map from moment to outcome) are validated and stored; any other field is stored as given, as long as
    JSON can hold it. A field that is None counts as absent. Redeclaring replaces the whole rule."""
    nid = _neuron(graph, id, CONSTRAINT)
    props = _rule(shape, paths, record, fields)
    with graph.lock:
        existing = graph.node(nid)
        stale = sorted(set(existing.props) - set(props)) if existing is not None else []
        graph.add_node(nid, CONSTRAINT, FACT, **props)
        if stale:
            graph.unset_props(nid, *stale)
    return nid


def _where(value, what):
    """A filter map ``{name: [allowed JSON scalar, ...]}``, checked and copied; None stays None."""
    if value is None:
        return None
    if not isinstance(value, dict) or not value:
        raise ValueError(f"{what} must be a non-empty object of name -> list of allowed values (omit it to match any)")
    out = {}
    for key, allowed in value.items():
        _name(key, f"{what} key")
        if not isinstance(allowed, list) or not allowed:
            raise ValueError(f"{what}[{key!r}] must be a non-empty list of allowed values")
        for v in allowed:
            if not (v is None or isinstance(v, (str, bool, int))
                    or (isinstance(v, float) and math.isfinite(v))):
                raise ValueError(f"{what}[{key!r}] may only hold JSON scalars (string, number, boolean, null)")
        out[key] = list(allowed)
    return out


def _same_scalar(a, b):
    """JSON equality: a boolean never equals a number, 1 equals 1.0."""
    return isinstance(a, bool) == isinstance(b, bool) and (a is None) == (b is None) and a == b


def _matches(where, values):
    """True when ``where`` is absent or every named value (missing counts as null) is one of its allowed values."""
    if not where:
        return True
    if not isinstance(values, dict):
        return False
    return all(any(_same_scalar(values.get(k), v) for v in allowed) for k, allowed in where.items())


def declare_signal(graph, id, on, relation, delta, src=None, *, src_where=None, dst_where=None, record=None,
                   where=None):
    """Declare (or redeclare) a learning signal; returns its neuron id.

    ``src`` is required by ``committed`` and ``recorded`` and refused by the others; ``src_where``/``dst_where`` only
    by ``co_committed``; ``record`` (required) and ``where`` only by ``recorded``. A where map is ``{name: [allowed
    JSON scalar, ...]}``; a name the neuron's props (or the record's data) lack counts as null."""
    nid = _neuron(graph, id, SIGNAL)
    _name(relation, "relation")
    if on not in SIGNAL_ON:
        raise ValueError(f"on must be one of {SIGNAL_ON}, got {on!r}")
    if isinstance(delta, bool) or not isinstance(delta, Real) or not math.isfinite(delta) or delta == 0:
        raise ValueError(f"delta must be a non-zero number, got {delta!r}")
    if on in ("committed", "recorded"):
        if not isinstance(src, str) or not src or graph.node(src) is None:
            raise ValueError(f"a {on} signal needs a src neuron that exists, got {src!r}")
    elif src is not None:
        raise ValueError(f"an {on} signal learns from the suggestion's `for`; it takes no src")
    filters = {"src_where": _where(src_where, "src_where"), "dst_where": _where(dst_where, "dst_where"),
               "record": record, "where": _where(where, "where")}
    if on == "recorded":
        _name(record, "record kind")
    allowed = {"co_committed": ("src_where", "dst_where"), "recorded": ("record", "where")}.get(on, ())
    extra = [k for k, v in filters.items() if v is not None and k not in allowed]
    if extra:
        raise ValueError(f"an {on} signal takes no {', '.join(extra)}")
    declared = {k: v for k, v in filters.items() if v is not None}
    with graph.lock:
        graph.add_node(nid, SIGNAL, FACT, on=on, relation=relation, delta=float(delta), src=src, **declared)
        stale = [k for k in SIGNAL_FILTERS if k not in declared and k in graph.node(nid).props]
        if stale:
            graph.unset_props(nid, *stale)
    return nid


def _declared(graph, type, *keys):
    prefix = f"{type}:"
    return sorted((n for n in graph.find(type=type, layer=FACT)
                   if n.id.startswith(prefix) and all(k in n.props for k in keys)), key=lambda n: n.id)


def constraints(graph):
    """The declared constraints, in id order, each with its id and every stored field.

    A rule declared in the ``constraint/v1`` form (any shape but ``path_hits_record``, or any of ``engine``, ``owner``,
    ``on_fail`` and the other fields) also carries ``enforced``: whether this engine evaluates it. A rule declared as
    0.2.0 declared it (``path_hits_record`` with ``paths`` and ``record`` only) is listed as 0.2.0 listed it, without
    the key; it is enforced."""
    found = []
    for n in _rules(graph):
        rule = {"id": n.id, **copy.deepcopy(n.props)}
        if n.props["shape"] != PATH_HITS_RECORD or set(n.props) - {"shape", "paths", "record"}:
            rule["enforced"] = _enforced_by(n.props)
        found.append(rule)
    return found


def _rules(graph):
    """The constraint neurons that hold a rule, in id order."""
    for n in _declared(graph, CONSTRAINT, "shape"):
        p = n.props
        if p["shape"] in SHAPES and not (p["shape"] in (PATH_HITS_RECORD, PATH) and "paths" not in p) \
                and not (p["shape"] == PATH_HITS_RECORD and "record" not in p):
            yield n


def _enforced(graph):
    """The constraints this engine evaluates, each as ``{"id", ...props}``; no copy, read only."""
    return [{"id": n.id, **n.props} for n in _rules(graph) if _enforced_by(n.props)]


def signals(graph, on=None):
    """The declared signals, in id order; only those for outcome ``on`` when given."""
    return [{"id": n.id, "on": n.props["on"], "relation": n.props["relation"],
             "delta": n.props["delta"], "src": n.props.get("src"),
             **{k: copy.deepcopy(n.props[k]) for k in SIGNAL_FILTERS if n.props.get(k) is not None}}
            for n in _declared(graph, SIGNAL, "on", "relation", "delta") if on is None or n.props["on"] == on]


_RECORD_REF_RE = re.compile(r"^episode\.records\[([^\]]+)\]")


def _rule_record_kinds(rule):
    kinds = set()
    if isinstance(rule.get("record"), str) and rule["record"]:
        kinds.add(rule["record"])
    for val in rule.values():
        if isinstance(val, str):
            m = _RECORD_REF_RE.match(val)
            if m:
                kinds.add(m.group(1))
    return kinds


def constraint_record_kinds(graph):
    """The record kinds some constraint reads: recording one of them re-checks the open commitments."""
    kinds = set()
    for c in _enforced(graph):
        kinds.update(_rule_record_kinds(c))
    return kinds


def _fact_paths(graph, start, rels):
    frontier = [[start]]
    for rel in rels:
        frontier = [p + [e.dst] for p in frontier for e in graph.out(p[-1], rel, FACT)]
    return frontier


def _as_list(val):
    if val is None:
        return []
    if isinstance(val, (list, tuple, set)):
        return list(val)
    return [val]


def _walk_value(obj, parts):
    current = [obj]
    for part in parts:
        nxt = []
        for item in current:
            if isinstance(item, dict) and part in item and item[part] is not None:
                val = item[part]
                if isinstance(val, list):
                    nxt.extend(val)
                else:
                    nxt.append(val)
        current = nxt
    return current


def _resolve_from_nodes(graph, node_ids, parts):
    current_nodes = [nid for nid in node_ids if graph.node(nid) is not None]
    idx = 0
    while idx < len(parts):
        part = parts[idx]
        if part == "id":
            return list(current_nodes)
        if part == "type":
            return [graph.node(nid).type for nid in current_nodes if graph.node(nid) is not None]
        if part == "props":
            rest = parts[idx + 1:]
            out = []
            for nid in current_nodes:
                node = graph.node(nid)
                if node is not None:
                    out.extend(_walk_value(node.props, rest))
            return out
        # Either a relation hop or a direct property shorthand (e.g. subject.category -> node.props['category'])
        next_nodes = []
        for nid in current_nodes:
            next_nodes.extend(e.dst for e in graph.out(nid, part, FACT))
        if next_nodes:
            current_nodes = next_nodes
            idx += 1
            continue
        # Fallback to property lookup on current_nodes
        rest = parts[idx:]
        out = []
        for nid in current_nodes:
            node = graph.node(nid)
            if node is not None:
                out.extend(_walk_value(node.props, rest))
        return out
    return list(current_nodes)


def _resolve_ref(graph, item, records, episode, operand):
    """Resolve a constraint operand or reference to a list of values (or return None if unresolved)."""
    if not isinstance(operand, str):
        return _as_list(operand)
    ep = episode or {}
    ctx = ep.get("context") if isinstance(ep.get("context"), dict) else (ep.get("props") if isinstance(ep.get("props"), dict) else {})
    if operand == "subject":
        return [item] if graph.node(item) is not None else []
    if operand.startswith("subject."):
        if graph.node(item) is None:
            return []
        return _resolve_from_nodes(graph, [item], operand.split(".")[1:])
    if operand == "episode.subject":
        subj = ep.get("subject")
        return [subj] if isinstance(subj, str) and subj else []
    if operand.startswith("episode.subject."):
        subj = ep.get("subject")
        if not isinstance(subj, str) or not subj or graph.node(subj) is None:
            return []
        return _resolve_from_nodes(graph, [subj], operand.split(".")[2:])
    if operand == "episode.task":
        task = ep.get("task") or ctx.get("task")
        return [task] if isinstance(task, str) and task else []
    if operand == "episode.commitments":
        comms = ep.get("commitments") or []
        return [c["item"] for c in comms if isinstance(c, dict) and c.get("status") == "committed" and "item" in c]
    if operand == "episode.records":
        return list(records or ())
    if operand.startswith("episode.context."):
        return _walk_value(ctx, operand.split(".")[2:])
    m = re.match(r"^episode\.records\[([^\]]+)\](?:\.(.*))?$", operand)
    if m:
        kind, tail = m.group(1), m.group(2)
        matched = [r for r in (records or ()) if isinstance(r, dict) and r.get("kind") == kind]
        if not tail:
            return matched
        if tail == "mentions":
            return [x for r in matched for x in (r.get("mentions") or ())]
        if tail.startswith("data."):
            data_parts = tail.split(".")[1:]
            out = []
            for r in matched:
                if isinstance(r.get("data"), dict):
                    out.extend(_walk_value(r["data"], data_parts))
            return out
        return []
    if ":" in operand:
        head, *rest = operand.split(".")
        if graph.node(head) is not None:
            return _resolve_from_nodes(graph, [head], rest)
    return [operand]


def _cmp_values(left, op, right):
    if op in ("=", "=="):
        if isinstance(left, bool) or isinstance(right, bool):
            return left is right
        return left == right
    if op in ("!=", "≠"):
        return not _cmp_values(left, "=", right)
    if isinstance(left, bool) or isinstance(right, bool):
        return False
    if isinstance(left, Real) and isinstance(right, Real):
        if not (math.isfinite(left) and math.isfinite(right)):
            return False
    elif not (isinstance(left, str) and isinstance(right, str)):
        return False
    if op == "<":
        return left < right
    if op in ("<=", "≤"):
        return left <= right
    if op == ">":
        return left > right
    if op in (">=", "≥"):
        return left >= right
    return False


def _evaluate_rule(graph, c, item, records, episode):
    shape = c["shape"]
    if shape == PATH_HITS_RECORD or (shape == PATH and c.get("expect") == "absent"):
        if "record" in c:
            mentioned = {m for r in (records or ()) if r.get("kind") == c["record"] for m in r.get("mentions") or ()}
            label = f"mentioned by a {c['record']!r} record"
        else:
            mentioned = set(_resolve_ref(graph, item, records, episode, c.get("against")))
            label = f"in {c.get('against')!r}"
        if not mentioned:
            return None
        for rels in c["paths"]:
            hit = next((p for p in _fact_paths(graph, item, rels) if p[-1] in mentioned), None)
            if hit is not None:
                route = "".join(f" -{rel}-> {node}" for rel, node in zip(rels, hit[1:]))
                return f"{c['id']}: {item}{route}, {label}"
        return None

    if shape == PATH and c.get("expect") == "present":
        all_paths = [p for rels in c["paths"] for p in _fact_paths(graph, item, rels)]
        if "record" in c or "against" in c:
            target = ({m for r in (records or ()) if r.get("kind") == c["record"] for m in r.get("mentions") or ()}
                      if "record" in c else set(_resolve_ref(graph, item, records, episode, c.get("against"))))
            if any(p[-1] in target for p in all_paths):
                return None
            return f"{c['id']}: no path from {item} reaches required target"
        if all_paths:
            return None
        return f"{c['id']}: no path from {item} along {c['paths']}"

    if shape == PATH and c.get("expect") == "all_in":
        target = ({m for r in (records or ()) if r.get("kind") == c["record"] for m in r.get("mentions") or ()}
                  if "record" in c else set(_resolve_ref(graph, item, records, episode, c.get("against"))))
        ends = [p[-1] for rels in c["paths"] for p in _fact_paths(graph, item, rels)]
        missing = [end for end in ends if end not in target]
        if missing:
            return f"{c['id']}: {item} requires {missing[0]} which is not in {c.get('against') or c.get('record')}"
        return None

    if shape == "membership":
        vals = _resolve_ref(graph, item, records, episode, c.get("values"))
        if not vals:
            return f"{c['id']}: unresolved {c.get('values')!r} on {item}"
        allowed = c.get("allowed") or []
        expect = c.get("expect")
        if expect == "in" and all(any(_cmp_values(v, "=", a) for a in allowed) for v in vals):
            return None
        if expect == "not_in" and all(not any(_cmp_values(v, "=", a) for a in allowed) for v in vals):
            return None
        return f"{c['id']}: {c.get('values')} {vals!r} failed membership {expect} {allowed!r}"

    if shape == "compare":
        left_vals = _resolve_ref(graph, item, records, episode, c.get("left"))
        right_vals = _resolve_ref(graph, item, records, episode, c.get("right"))
        if len(left_vals) != 1 or len(right_vals) != 1:
            return f"{c['id']}: unresolved comparison operands for {item}"
        if _cmp_values(left_vals[0], c.get("op"), right_vals[0]):
            return None
        return f"{c['id']}: {left_vals[0]!r} {c.get('op')} {right_vals[0]!r} did not hold for {item}"

    if shape == "count":
        items = _resolve_ref(graph, item, records, episode, c.get("set"))
        n = len(items)
        min_v = c.get("min")
        max_v = c.get("max")
        if isinstance(min_v, int) and not isinstance(min_v, bool) and n < min_v:
            return f"{c['id']}: count of {c.get('set')} is {n}, below min {min_v}"
        if isinstance(max_v, int) and not isinstance(max_v, bool) and n > max_v:
            return f"{c['id']}: count of {c.get('set')} is {n}, above max {max_v}"
        return None

    if shape == "required":
        vals = _resolve_ref(graph, item, records, episode, c.get("ref"))
        if vals:
            return None
        return f"{c['id']}: required reference {c.get('ref')!r} is missing or empty"

    if shape == "scope":
        a_vals = _resolve_ref(graph, item, records, episode, c.get("a"))
        b_vals = _resolve_ref(graph, item, records, episode, c.get("b"))
        if len(a_vals) != 1 or len(b_vals) != 1:
            return f"{c['id']}: unresolved scope operands for {item}"
        a_obj, b_obj = a_vals[0], b_vals[0]
        for key in c.get("keys") or ():
            av = a_obj.get(key) if isinstance(a_obj, dict) else (a_obj if key == "id" and isinstance(a_obj, str) else None)
            bv = b_obj.get(key) if isinstance(b_obj, dict) else (b_obj if key == "id" and isinstance(b_obj, str) else None)
            if av is None or bv is None or not _cmp_values(av, "=", bv):
                return f"{c['id']}: scope mismatch on key {key!r}"
        return None

    return None


def violations(graph, item, records, episode=None):
    """Every constraint ``item`` breaks given an episode's ``records`` (dicts with ``kind`` and ``mentions``) and
    optional ``episode`` state dict, in constraint id order, as ``{"constraint", "reason", "on_fail"}``. Reads facts
    and episode records/context only; writes nothing. Only the enforced constraints take part."""
    found = []
    enforced = _enforced(graph)
    if graph.node(item) is None:
        for c in enforced:
            if c["shape"] == "required" and c.get("ref", "").startswith("subject"):
                found.append({"constraint": c["id"], "reason": f"{c['id']}: unknown neuron {item!r}",
                              "on_fail": c.get("on_fail", "refuse")})
        return found
    for c in enforced:
        reason = _evaluate_rule(graph, c, item, records, episode)
        if reason is not None:
            found.append({"constraint": c["id"], "reason": reason, "on_fail": c.get("on_fail", "refuse")})
    return found


class Vetoed(Exception):
    """A commitment a declared constraint forbids; nothing was written."""

    def __init__(self, item, reason, on_fail='refuse'):
        super().__init__(reason)
        self.item = item
        self.reason = reason
        self.on_fail = on_fail


class EpisodeClosed(Exception):
    """A write to a closed episode, or closing it again with another outcome."""


class AlreadySettled(Exception):
    """Settling a suggestion that already has an outcome."""


def _masked(value):
    if isinstance(value, str):
        return mask(value)
    if isinstance(value, dict):
        return {str(k): _masked(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_masked(v) for v in value]
    return value


def _storable(value, what):
    """``value`` as it will be logged, refusing what JSON can't hold (sets, objects, NaN) before anything is written."""
    try:
        json.dumps(value, allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{what} must hold only JSON values: {exc}") from None
    return value


def _number(value, what):
    if isinstance(value, bool) or not isinstance(value, Real) or not math.isfinite(value):
        raise ValueError(f"{what} must be a finite number, got {value!r}")
    return float(value)


class EpisodeBrain:
    """The episode API over a brain: open, record, suggest, commit, withdraw, settle, read and list.

    An episode is one EPISODIC neuron; every operation is one logged write to it, so an episode, its idempotency keys
    and its commitments survive a restart with the brain. Each operation holds the graph's lock."""

    def __init__(self, graph):
        self.graph = graph

    # ------------------------------------------------------------------ helpers

    def _node(self, ep):
        n = self.graph.node(ep) if isinstance(ep, str) else None
        if n is None or n.type != EPISODE or n.layer != EPISODIC:
            raise KeyError(f"no episode {ep!r}")
        return n

    def _open(self, ep):
        n = self._node(ep)
        if n.props["status"] != "open":
            raise EpisodeClosed(f"episode {ep} is closed")
        return n

    def _replay(self, n, key, op):
        """The stored result for ``key`` with ``"replayed": True``; a key belongs to one operation of one episode."""
        if key is None:
            return None
        if not isinstance(key, str) or not key:
            raise ValueError(f"idempotency_key must be a non-empty string, got {key!r}")
        found = n.props["keys"].get(key)
        if found is None:
            return None
        if found["op"] != op:
            raise ValueError(f"idempotency_key {key!r} was used by {found['op']}, not {op}")
        return dict(copy.deepcopy(found["result"]), replayed=True)

    def _write(self, n, key, op, result, **changes):
        if key is not None:
            changes["keys"] = dict(n.props["keys"], **{key: {"op": op, "result": copy.deepcopy(result)}})
        self.graph.set_props(n.id, **copy.deepcopy(changes))
        return result

    def _item(self, item, what="item"):
        if not isinstance(item, str) or not item or self.graph.node(item) is None:
            raise ValueError(f"{what} must be an existing neuron id, got {item!r}")
        return item

    @staticmethod
    def _vetoes(found):
        return "; ".join(v["reason"] for v in found)

    @staticmethod
    def _on_fail_for(found, moment='suggest'):
        """The on_fail action for ``moment`` from the first violation in ``found``; 'refuse' when absent."""
        if not found:
            return 'refuse'
        value = found[0].get('on_fail', 'refuse')
        if value is None:
            return 'refuse'
        if isinstance(value, dict):
            return value.get(moment, 'refuse')
        return value

    def _learned(self, candidate, for_item):
        """Sum of effective LEARNED weights of the declared signals' relations into ``candidate``, each distinct
        (source, relation) once."""
        sources = set()
        for sig in signals(self.graph):
            src = for_item if sig["on"] in ("accepted", "rejected", "co_committed") else sig["src"]
            if src is not None:
                sources.add((src, sig["relation"]))
        return sum(self.graph.effective_weight(src, rel, candidate, LEARNED) for src, rel in sorted(sources))

    # ------------------------------------------------------------------ writes

    def open_episode(self, kind, context=None, subject=None):
        _name(kind, "kind")
        if ":" in kind:
            raise ValueError(f"kind must not contain ':', got {kind!r}")
        if context is not None and not isinstance(context, dict):
            raise ValueError(f"context must be a dict, got {context!r}")
        if subject is not None:
            _name(subject, "subject")
        context = _storable(_masked(context or {}), "context")
        with self.graph.lock:
            counter = self.graph.node(COUNTER)
            if counter is None:
                counter = self.graph.add_node(COUNTER, "episode_counter", EPISODIC, next={}, opened=0)
            elif (counter.type, counter.layer) != ("episode_counter", EPISODIC):
                raise ValueError(f"{COUNTER!r} is a {counter.layer} {counter.type!r} neuron, not the episode counter")
            n = counter.props["next"].get(kind, 1)
            while self.graph.node(f"{kind}:{n:04d}") is not None:
                n += 1
            ep = f"{kind}:{n:04d}"
            order = counter.props["opened"] + 1
            self.graph.set_props(COUNTER, next=dict(counter.props["next"], **{kind: n + 1}), opened=order)
            initial_task = context.get("task") if isinstance(context.get("task"), str) and context.get("task") else None
            if initial_task is not None:
                tn = self.graph.node(initial_task)
                if tn is None or tn.layer != FACT:
                    raise ValueError(f"task {initial_task!r} must be an existing FACT neuron")
            ep_props = dict(
                kind=kind, status="open", outcome=None,
                opened_at=self.graph.clock(), closed_at=None, subject=subject,
                context=context, order=order, pending_suggestion=None,
                suggestions=[], commitments=[], records=[], keys={},
            )
            if initial_task is not None:
                ep_props["task"] = initial_task
            self.graph.add_node(ep, EPISODE, EPISODIC, **ep_props)
            return ep

    def advance(self, ep, to_task=None):
        """Move ``ep`` to the next task in the FACT task graph, lapsing any pending suggestion."""
        with self.graph.lock:
            n = self._open(ep)
            p = n.props
            current_task = p.get("task")
            if to_task is not None:
                _name(to_task, "to_task")
                target_node = self.graph.node(to_task)
                if target_node is None or target_node.layer != FACT:
                    raise ValueError(f"to_task {to_task!r} must be an existing FACT neuron")
                if current_task is not None:
                    # Verify to_task is reachable from current_task via 1 or more `next` FACT edges
                    visited = set()
                    frontier = [e.dst for e in self.graph.out(current_task, "next", FACT)]
                    reachable = False
                    while frontier:
                        curr = frontier.pop(0)
                        if curr == to_task:
                            reachable = True
                            break
                        if curr not in visited:
                            visited.add(curr)
                            frontier.extend(e.dst for e in self.graph.out(curr, "next", FACT) if e.dst not in visited)
                    if not reachable:
                        raise ValueError(f"task {to_task!r} is not reachable from {current_task!r} via 'next' synapses")
                next_task = to_task
            else:
                if current_task is None:
                    # Find initial task in FACT layer (a task neuron with no incoming 'next' edges or order==1)
                    tasks = [t for t in self.graph.find(type="task", layer=FACT)
                             if not self.graph.inn(t.id, "next", FACT)]
                    tasks.sort(key=lambda t: (t.props.get("order", 999999), t.id))
                    if len(tasks) != 1:
                        raise ValueError("episode has no current task and no unique root task neuron exists")
                    next_task = tasks[0].id
                else:
                    outs = self.graph.out(current_task, "next", FACT)
                    if not outs:
                        raise ValueError(f"task {current_task!r} has no outgoing 'next' synapse")
                    if len(outs) > 1:
                        raise ValueError(f"task {current_task!r} has multiple 'next' synapses; specify 'to_task'")
                    next_task = outs[0].dst
            changes = {"task": next_task}
            if p["pending_suggestion"] is not None:
                changes.update(self._settled(p, p["pending_suggestion"], "lapsed"))
            self._write(n, None, "advance", None, **changes)
            return self._view(self._node(ep))

    def record(self, ep, kind, data=None, mentions=(), idempotency_key=None):
        with self.graph.lock:
            n = self._open(ep)
            replayed = self._replay(n, idempotency_key, "record")
            if replayed is not None:
                return replayed
            _name(kind, "record kind")
            if data is not None and not isinstance(data, dict):
                raise ValueError(f"data must be a dict, got {data!r}")
            if isinstance(mentions, (str, bytes)) or not isinstance(mentions, (list, tuple)):
                raise ValueError(f"mentions must be a list of neuron ids, got {mentions!r}")
            mentions = [_name(m, "mention") for m in mentions]
            checked = constraint_record_kinds(self.graph)
            if kind in checked:  # a constraint reads these: a mention no path can reach would veto nothing, silently
                unknown = [m for m in mentions if self.graph.node(m) is None]
                if unknown:
                    raise ValueError(f"a {kind!r} record is read by a constraint, so its mentions must be existing "
                                     f"neuron ids; unknown: {unknown!r}")
            else:
                near = sorted(k for k in checked if k.casefold() == kind.casefold())
                if near:
                    raise ValueError(f"record kind {kind!r} is not read by any constraint, but {near[0]!r} is; "
                                     f"kinds are case-sensitive")
            data = _storable(_masked(data or {}), "data")
            p = n.props
            rid = f"{ep}:r{len(p['records']) + 1:03d}"
            records = p["records"] + [{"id": rid, "kind": kind, "data": data, "mentions": mentions,
                                       "at": self.graph.clock()}]
            changes = {"records": records}
            conflicts = []
            if kind in checked:
                ep_state = dict(p, records=records)
                for c in p["commitments"]:
                    if c["status"] == "committed":
                        found = violations(self.graph, c["item"], records, episode=ep_state)
                        if found:
                            conflicts.append({"commitment": c["id"], "item": c["item"],
                                              "reason": self._vetoes(found),
                                              "on_fail": self._on_fail_for(found, 'recheck')})
            if kind == "declined" and p["pending_suggestion"] is not None:
                changes.update(self._settled(p, p["pending_suggestion"], "rejected"))
            return self._write(n, idempotency_key, "record", {"record": rid, "conflicts": conflicts}, **changes)

    def _settled(self, p, sid, outcome):
        suggestions = [dict(s, outcome=outcome, settled_at=self.graph.clock()) if s["id"] == sid else s
                       for s in p["suggestions"]]
        pending = None if p["pending_suggestion"] == sid else p["pending_suggestion"]
        return {"suggestions": suggestions, "pending_suggestion": pending}

    def query(self, spec=None):
        """Execute a deterministic query over the brain's FACT and LEARNED layers."""
        from .query import query_graph
        return query_graph(self.graph, spec)

    def suggest(self, ep, need, candidates=None, for_item=None, *, query=None):
        with self.graph.lock:
            n = self._open(ep)
            _name(need, "need")
            if for_item is not None:
                self._item(for_item, "for_item")
            if candidates is not None and query is not None:
                raise ValueError("give 'candidates' or 'query', not both")
            if query is not None:
                if not isinstance(query, dict):
                    raise ValueError(f"query must be a dict, got {query!r}")
                from .query import query_graph
                candidates = query_graph(self.graph, dict(query, select="candidates"))["items"]
            if isinstance(candidates, (str, bytes, dict)) or not isinstance(candidates, (list, tuple)):
                raise ValueError(f"candidates must be a list of {{'item', 'prior'}}, got {candidates!r}")
            seen, unique = set(), []
            for cand in candidates:
                if not isinstance(cand, dict):
                    raise ValueError(f"a candidate must be a dict, got {cand!r}")
                item = self._item(cand.get("item"), "candidate item")
                prior = _number(cand.get("prior", 0.0), "prior")
                if item not in seen:
                    seen.add(item)
                    unique.append((item, prior))
            p = n.props
            committed = {c["item"] for c in p["commitments"] if c["status"] == "committed"}
            rejected = {s["item"] for s in p["suggestions"] if s["outcome"] == "rejected"}
            ranked, vetoed = [], []
            for item, prior in unique:
                if item in committed or item in rejected:
                    continue
                found = violations(self.graph, item, p["records"], episode=p)
                if found:
                    vetoed.append({"item": item, "reason": self._vetoes(found),
                                   "on_fail": self._on_fail_for(found, 'suggest')})
                    continue
                learned = round(self._learned(item, for_item), 6)
                ranked.append({"item": item, "prior": prior, "learned": learned, "score": round(prior + learned, 6)})
            ranked.sort(key=lambda r: -r["score"])  # stable: ties keep the candidates' order
            changes = {}
            if p["pending_suggestion"] is not None:
                changes.update(self._settled(p, p["pending_suggestion"], "lapsed"))
            suggestions = changes.get("suggestions", p["suggestions"])
            sid, win = None, None
            if ranked:
                win = dict(ranked[0])
                sid = f"{ep}:s{len(suggestions) + 1:03d}"
                suggestions = suggestions + [{"id": sid, "need": need, "for": for_item, "item": win["item"],
                                              "score": win["score"], "outcome": None, "at": self.graph.clock(),
                                              "settled_at": None}]
                changes.update(suggestions=suggestions, pending_suggestion=sid)
            if changes:
                self._write(n, None, "suggest", None, **changes)
            return {"suggestion": sid, "winner": win, "ranked": ranked, "vetoed": vetoed}

    def commit(self, ep, item, qty=1, idempotency_key=None):
        with self.graph.lock:
            n = self._open(ep)
            replayed = self._replay(n, idempotency_key, "commit")
            if replayed is not None:
                return replayed
            self._item(item)
            if isinstance(qty, bool) or not isinstance(qty, int) or qty < 1:
                raise ValueError(f"qty must be a positive integer, got {qty!r}")
            p = n.props
            prospective = dict(p, commitments=p["commitments"] + [{"item": item, "qty": qty, "status": "committed"}])
            found = violations(self.graph, item, p["records"], episode=prospective)
            if found:
                on_fail_action = self._on_fail_for(found, 'act')
                raise Vetoed(item, self._vetoes(found), on_fail=on_fail_action)
            changes = {}
            pending = p["pending_suggestion"]
            accepts = pending is not None and next(s for s in p["suggestions"] if s["id"] == pending)["item"] == item
            if accepts:
                changes.update(self._settled(p, pending, "accepted"))
            commitment = {"id": f"{ep}:c{len(p['commitments']) + 1:03d}", "item": item, "qty": qty,
                          "status": "committed", "suggestion": pending if accepts else None,
                          "at": self.graph.clock()}
            changes["commitments"] = p["commitments"] + [commitment]
            return self._write(n, idempotency_key, "commit", {"commitment": dict(commitment)}, **changes)

    def withdraw(self, ep, commitment_id):
        with self.graph.lock:
            n = self._open(ep)
            commitments = n.props["commitments"]
            if not any(c["id"] == commitment_id for c in commitments):
                raise KeyError(f"no commitment {commitment_id!r} in {ep}")
            if all(c["status"] == "withdrawn" for c in commitments if c["id"] == commitment_id):
                return None
            commitments = [dict(c, status="withdrawn") if c["id"] == commitment_id else c for c in commitments]
            self._write(n, None, "withdraw", None, commitments=commitments)
            return None

    def settle(self, ep, suggestion_id, outcome, idempotency_key=None):
        with self.graph.lock:
            n = self._open(ep)
            replayed = self._replay(n, idempotency_key, "settle")
            if replayed is not None:
                return replayed
            if outcome not in OUTCOMES:
                raise ValueError(f"outcome must be one of {OUTCOMES}, got {outcome!r}")
            s = next((s for s in n.props["suggestions"] if s["id"] == suggestion_id), None)
            if s is None:
                raise KeyError(f"no suggestion {suggestion_id!r} in {ep}")
            if s["outcome"] is not None:
                raise AlreadySettled(f"{suggestion_id} is already {s['outcome']}")
            result = {"suggestion": suggestion_id, "outcome": outcome}
            return self._write(n, idempotency_key, "settle", result, **self._settled(n.props, suggestion_id, outcome))

    def close_episode(self, ep, outcome, idempotency_key=None):
        """Close ``ep`` with ``outcome`` and learn from it once.

        A key replays before anything else, and so does closing again with the same outcome; another outcome, or any
        other write afterwards, raises EpisodeClosed. A suggestion still pending lapses. Then each declared signal
        teaches each synapse at most once, with ``episode=ep`` so the synapse counts distinct episodes:

        - ``accepted``/``rejected``: ``for -relation-> item`` of the suggestions with that outcome; a rejected one whose
          item is committed (not withdrawn) counts as accepted; lapsed ones and those without ``for`` teach nothing.
          When one episode settles the same (for, item) both ways, its last settled suggestion decides.
        - ``committed``: ``src -relation-> item`` for every commitment not withdrawn.
        - ``co_committed``: ``a -relation-> b`` for every ordered pair of distinct items of commitments not withdrawn
          where a's FACT props match ``src_where``, b's match ``dst_where`` and b was committed at or after a; a pair
          an accepted/rejected verdict of this episode already taught on the same relation is skipped.
        - ``recorded``: ``src -relation-> m`` for every existing neuron ``m`` a record of kind ``record`` mentions,
          when the record's data matches ``where``.

        A neuron deleted since it was suggested or committed teaches nothing, so ``learned`` is exactly what is applied.

        The close is written first, with what it will learn, and the reinforcements follow: a crash between the two
        loses that episode's learning rather than ever learning it twice."""
        with self.graph.lock:
            n = self._node(ep)
            replayed = self._replay(n, idempotency_key, "close")
            if replayed is not None:
                return replayed
            _name(outcome, "outcome")
            p = n.props
            if p["status"] != "open":
                if p["outcome"] == outcome:
                    return dict(copy.deepcopy(p["closed"]), replayed=True)
                raise EpisodeClosed(f"episode {ep} is already closed as {p['outcome']!r}")
            changes = {}
            if p["pending_suggestion"] is not None:
                changes.update(self._settled(p, p["pending_suggestion"], "lapsed"))
            suggestions = changes.get("suggestions", p["suggestions"])
            kept_commitments = [c for c in p["commitments"] if c["status"] == "committed"]
            kept = [c["item"] for c in kept_commitments]
            plan, seen = [], set()

            def teach(sig, src, dst):
                if (sig["id"], src, dst) not in seen and self.graph.node(src) and self.graph.node(dst):
                    seen.add((sig["id"], src, dst))
                    plan.append({"signal": sig["id"], "src": src, "relation": sig["relation"], "dst": dst,
                                 "delta": sig["delta"]})

            declared = signals(self.graph)
            # (for, item) -> what the last settled suggestion for that pair teaches. Creation order is settlement
            # order: at most one suggestion is unsettled at a time (suggest lapses the pending one), and none settles
            # twice (AlreadySettled).
            verdicts = {}
            for sug in suggestions:
                taught = "accepted" if sug["outcome"] == "rejected" and sug["item"] in kept else sug["outcome"]
                if taught in ("accepted", "rejected") and sug["for"] is not None:
                    verdicts.pop((sug["for"], sug["item"]), None)
                    verdicts[(sug["for"], sug["item"])] = taught
            for (src, item), taught in verdicts.items():
                for sig in declared:
                    if sig["on"] == taught:
                        teach(sig, src, item)
            for item in kept:
                for sig in declared:
                    if sig["on"] == "committed":
                        teach(sig, sig["src"], item)
            by_verdict = {}  # accepted/rejected -> the relations its signals teach
            for sig in declared:
                if sig["on"] in ("accepted", "rejected"):
                    by_verdict.setdefault(sig["on"], set()).add(sig["relation"])

            def fact_matches(where, item):
                if not where:
                    return True
                node = self.graph.node(item)
                return node is not None and node.layer == FACT and _matches(where, node.props)

            for sig in declared:
                if sig["on"] != "co_committed":
                    continue
                for a in kept_commitments:
                    if not fact_matches(sig.get("src_where"), a["item"]):
                        continue
                    for b in kept_commitments:
                        if a is b or a["item"] == b["item"] or b.get("at", 0) < a.get("at", 0):
                            continue
                        if sig["relation"] in by_verdict.get(verdicts.get((a["item"], b["item"])), ()):
                            continue
                        if fact_matches(sig.get("dst_where"), b["item"]):
                            teach(sig, a["item"], b["item"])
            def learnable(nid):
                # A record mentions what its caller likes: only plain facts learn from it, never a rule, a consult
                # neuron or a pack's manifest (a learned synapse there would block its owner from removing it).
                node = self.graph.node(nid)
                return node is not None and node.layer == FACT \
                    and node.type not in (CONSTRAINT, SIGNAL, PACK_MANIFEST) and not node.type.startswith("consult_")

            for sig in declared:
                if sig["on"] != "recorded" or not learnable(sig["src"]):
                    continue
                for rec in p["records"]:
                    if rec["kind"] == sig["record"] and _matches(sig.get("where"), rec.get("data")):
                        for m in rec.get("mentions", ()):
                            if learnable(m):
                                teach(sig, sig["src"], m)
            result = {"episode": ep, "learned": plan}
            changes.update(status="closed", outcome=outcome, closed_at=self.graph.clock(), closed=result)
            self._write(n, idempotency_key, "close", result, **changes)
            for x in plan:
                self.graph.reinforce(x["src"], x["relation"], x["dst"], x["delta"], episode=ep)
            return copy.deepcopy(result)

    # ------------------------------------------------------------------- reads

    def _view(self, n):
        p = copy.deepcopy(n.props)
        view = {"id": n.id, "kind": p["kind"], "status": p["status"], "outcome": p["outcome"],
                "opened_at": p["opened_at"], "closed_at": p["closed_at"], "subject": p["subject"],
                "props": p["context"], "pending_suggestion": p["pending_suggestion"],
                "suggestions": p["suggestions"], "commitments": p["commitments"], "records": p["records"]}
        if "task" in p:
            view["task"] = p["task"]
        return view

    def episode(self, ep):
        with self.graph.lock:
            return self._view(self._node(ep))

    def episodes(self, status=None, kind=None, props=None):
        """At most LIST_LIMIT episodes in memory, oldest first, filtered by status, kind and context values."""
        with self.graph.lock:
            found = [n for n in self.graph.find(type=EPISODE, layer=EPISODIC)
                     if (status is None or n.props["status"] == status)
                     and (kind is None or n.props["kind"] == kind)
                     and all(n.props["context"].get(k) == v for k, v in (props or {}).items())]
            found.sort(key=lambda n: n.props["order"])
            return [self._view(n) for n in found[:LIST_LIMIT]]
