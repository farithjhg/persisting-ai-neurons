"""Deterministic graph query engine over FACT and LEARNED neurons.

Standard library only; no LLM or external dependencies. Evaluates structured node filters, multi-hop relation
traversals, property comparisons, deterministic text/alias matching, counts, path inspections, and candidate discovery
for ``EpisodeBrain.suggest``.
"""

import copy
import math
import re
import unicodedata
from numbers import Real

from .episodes import CONSTRAINT, SIGNAL
from .graph import FACT, LEARNED

MAX_HOPS = 5
DEFAULT_LIMIT = 200
MAX_LIMIT = 1000
SELECTS = ("nodes", "count", "paths", "candidates")
DIRECTIONS = ("out", "in")
QUERY_LAYERS = ("fact", "learned", "both")
OPS = ("=", "!=", "<", "<=", ">", ">=", "in", "not_in", "contains")
RULES = (CONSTRAINT, SIGNAL)
TOKEN_RE = re.compile(r"[\w]+", re.UNICODE)


def _bad(message):
    raise ValueError(message)


def _check_keys(obj, what, allowed):
    if not isinstance(obj, dict):
        _bad(f"{what} must be an object")
    unknown = sorted(set(obj) - set(allowed))
    if unknown:
        _bad(f"unknown field(s) in {what}: {', '.join(unknown)}")


def _tokens(text):
    normalized = unicodedata.normalize("NFKC", text).lower()
    return [t for t in TOKEN_RE.findall(normalized) if t]


def _strings(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [x for x in value if isinstance(x, str)]
    return []


def _matches_text(node, query_text, fields=("name", "aliases", "description")):
    if not isinstance(query_text, str) or not query_text.strip():
        _bad("'text' filter must be a non-empty string")
    needle = unicodedata.normalize("NFKC", query_text).strip().lower()
    q_tokens = set(_tokens(needle))
    candidates = [node.id]
    for field in fields:
        candidates.extend(_strings(node.props.get(field)))
    for candidate in candidates:
        norm = unicodedata.normalize("NFKC", candidate).strip().lower()
        if not norm:
            continue
        if needle == norm or needle in norm or norm in needle:
            return True
        c_tokens = set(_tokens(norm))
        if q_tokens and c_tokens and (q_tokens <= c_tokens or c_tokens <= q_tokens):
            return True
        if len(q_tokens & c_tokens) >= 2:
            return True
    return False


def _compare_scalar(actual, op, expected):
    if op == "=":
        return actual == expected and type(actual) is type(expected) if isinstance(actual, bool) or isinstance(expected, bool) else actual == expected
    if op == "!=":
        return not _compare_scalar(actual, "=", expected)
    if op in ("<", "<=", ">", ">="):
        if isinstance(actual, bool) or isinstance(expected, bool):
            return False
        if isinstance(actual, Real) and isinstance(expected, Real):
            if not (math.isfinite(actual) and math.isfinite(expected)):
                return False
        elif not (isinstance(actual, str) and isinstance(expected, str)):
            return False
        if op == "<":
            return actual < expected
        if op == "<=":
            return actual <= expected
        if op == ">":
            return actual > expected
        return actual >= expected
    if op == "in":
        if not isinstance(expected, (list, tuple)):
            _bad("'in' operator requires a list")
        return any(_compare_scalar(actual, "=", item) for item in expected)
    if op == "not_in":
        if not isinstance(expected, (list, tuple)):
            _bad("'not_in' operator requires a list")
        return not any(_compare_scalar(actual, "=", item) for item in expected)
    if op == "contains":
        if isinstance(actual, (list, tuple)):
            return any(_compare_scalar(item, "=", expected) for item in actual)
        if isinstance(actual, str) and isinstance(expected, str):
            return expected.lower() in actual.lower()
        return False
    _bad(f"unknown comparison operator {op!r}")


def _matches_where(props, where):
    if where is None:
        return True
    if not isinstance(where, dict):
        _bad("'where' must be an object mapping property names to values or operator objects")
    for key, condition in where.items():
        if not isinstance(key, str) or not key:
            _bad("property names in 'where' must be non-empty strings")
        if key not in props:
            return False
        actual = props[key]
        if isinstance(condition, dict):
            if not condition:
                _bad(f"operator object for property {key!r} must not be empty")
            for op, expected in condition.items():
                if op not in OPS:
                    _bad(f"unknown operator {op!r} on property {key!r}: use {', '.join(OPS)}")
                if not _compare_scalar(actual, op, expected):
                    return False
        else:
            if not _compare_scalar(actual, "=", condition):
                return False
    return True


def _matches_node(node, spec, allow_rules=False):
    if node is None or node.layer != FACT:
        return False
    include_rules = bool(spec.get("include_rules", allow_rules))
    if not include_rules and node.type in RULES and spec.get("type") not in RULES:
        return False
    if "type" in spec and spec["type"] is not None:
        if not isinstance(spec["type"], str) or not spec["type"]:
            _bad("'type' must be a non-empty string")
        if node.type != spec["type"]:
            return False
    if "where" in spec and not _matches_where(node.props, spec["where"]):
        return False
    if "text" in spec and spec["text"] is not None:
        if not _matches_text(node, spec["text"]):
            return False
    return True


def _validate_step(step, index):
    _check_keys(step, f"traverse[{index}]", ("rel", "direction", "layer", "type", "where"))
    direction = step.get("direction", "out")
    if direction not in DIRECTIONS:
        _bad(f"traverse[{index}].direction must be 'out' or 'in', got {direction!r}")
    layer = step.get("layer", "fact")
    if layer not in QUERY_LAYERS:
        _bad(f"traverse[{index}].layer must be one of {QUERY_LAYERS}, got {layer!r}")
    rel = step.get("rel")
    if rel is not None:
        if isinstance(rel, str):
            if not rel:
                _bad(f"traverse[{index}].rel must be a non-empty string")
            rels = {rel}
        elif isinstance(rel, list) and rel and all(isinstance(r, str) and r for r in rel):
            rels = set(rel)
        else:
            _bad(f"traverse[{index}].rel must be a non-empty string or list of strings")
    else:
        rels = None
    if "type" in step and step["type"] is not None and (not isinstance(step["type"], str) or not step["type"]):
        _bad(f"traverse[{index}].type must be a non-empty string")
    if "where" in step and step["where"] is not None and not isinstance(step["where"], dict):
        _bad(f"traverse[{index}].where must be an object")
    return direction, layer, rels


def _step_edges(graph, nid, direction, layer, rels):
    found = {}
    layers = (FACT,) if layer == "fact" else (LEARNED,) if layer == "learned" else (FACT, LEARNED)
    for lyr in layers:
        edges = graph.out(nid, layer=lyr) if direction == "out" else graph.inn(nid, layer=lyr)
        for e in edges:
            if rels is not None and e.rel not in rels:
                continue
            target = e.dst if direction == "out" else e.src
            key = (e.src, e.rel, e.dst, target)
            if key not in found:
                fact_edge = graph.edge(e.src, e.rel, e.dst, FACT)
                found[key] = {
                    "src": e.src,
                    "rel": e.rel,
                    "dst": e.dst,
                    "target": target,
                    "fact_weight": fact_edge.weight if fact_edge is not None else 0.0,
                    "learned_weight": round(graph.effective_weight(e.src, e.rel, e.dst, LEARNED), 6),
                }
    return sorted(found.values(), key=lambda x: (x["rel"], x["target"], x["src"], x["dst"]))


def _node_view(node):
    return {"id": node.id, "type": node.type, "layer": node.layer, "props": copy.deepcopy(node.props)}


def query_graph(graph, spec=None):
    """Execute a deterministic query over ``graph`` and return a JSON-serializable result dict."""
    if spec is None:
        spec = {}
    _check_keys(spec, "query", ("start", "traverse", "select", "limit"))
    select = spec.get("select", "nodes")
    if select not in SELECTS:
        _bad(f"'select' must be one of {SELECTS}, got {select!r}")
    limit = spec.get("limit", DEFAULT_LIMIT)
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIMIT:
        _bad(f"'limit' must be an integer from 1 to {MAX_LIMIT}")

    start = spec.get("start") or {}
    _check_keys(start, "start", ("ids", "type", "where", "text", "include_rules"))
    if "where" in start and start["where"] is not None:
        _matches_where({}, start["where"]) if not start["where"] else None
        if not isinstance(start["where"], dict):
            _bad("'where' must be an object mapping property names to values or operator objects")
        for key, cond in start["where"].items():
            if not isinstance(key, str) or not key:
                _bad("property names in 'where' must be non-empty strings")
            if isinstance(cond, dict):
                if not cond:
                    _bad(f"operator object for property {key!r} must not be empty")
                for op, val in cond.items():
                    if op not in OPS:
                        _bad(f"unknown operator {op!r} on property {key!r}: use {', '.join(OPS)}")
                    if op in ("in", "not_in") and not isinstance(val, (list, tuple)):
                        _bad(f"{op!r} operator requires a list")

    traverse = spec.get("traverse") or []
    if not isinstance(traverse, list):
        _bad("'traverse' must be a list of step objects")
    if len(traverse) > MAX_HOPS:
        _bad(f"'traverse' supports at most {MAX_HOPS} hops, got {len(traverse)}")
    steps = [_validate_step(step, i) for i, step in enumerate(traverse)]

    with graph.lock:
        if "ids" in start and start["ids"] is not None:
            ids = start["ids"]
            if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i for i in ids):
                _bad("start.ids must be a non-empty list of neuron ids")
            seen = set()
            roots = []
            for nid in ids:
                if nid not in seen:
                    seen.add(nid)
                    node = graph.node(nid)
                    if _matches_node(node, start, allow_rules=True):
                        roots.append(node)
        else:
            roots = sorted(
                (n for n in graph.find(layer=FACT) if _matches_node(n, start)),
                key=lambda n: n.id,
            )

        paths = [[{"nodes": [n.id], "edges": []}] for n in roots]
        frontier = [p[0] for p in paths]

        for (direction, layer, rels), step_spec in zip(steps, traverse):
            next_frontier = []
            for path in frontier:
                current = path["nodes"][-1]
                for edge_info in _step_edges(graph, current, direction, layer, rels):
                    target_node = graph.node(edge_info["target"])
                    if not _matches_node(target_node, step_spec):
                        continue
                    next_frontier.append({
                        "nodes": path["nodes"] + [target_node.id],
                        "edges": path["edges"] + [{
                            "src": edge_info["src"],
                            "rel": edge_info["rel"],
                            "dst": edge_info["dst"],
                            "fact_weight": edge_info["fact_weight"],
                            "learned_weight": edge_info["learned_weight"],
                        }],
                    })
            frontier = next_frontier

        if select == "paths":
            items = []
            for p in frontier:
                prior = p["edges"][-1]["fact_weight"] if p["edges"] else 1.0
                learned = p["edges"][-1]["learned_weight"] if p["edges"] else 0.0
                items.append({
                    "nodes": p["nodes"],
                    "edges": p["edges"],
                    "prior": prior,
                    "learned": learned,
                })
            total = len(items)
            sliced = items[:limit]
            return {"select": "paths", "items": sliced, "count": len(sliced), "total": total}

        if select == "candidates":
            by_item = {}
            for p in frontier:
                target_id = p["nodes"][-1]
                prior = p["edges"][-1]["fact_weight"] if p["edges"] else 1.0
                if target_id not in by_item or prior > by_item[target_id]["prior"]:
                    by_item[target_id] = {"item": target_id, "prior": prior}
            ordered = sorted(by_item.values(), key=lambda c: (-c["prior"], c["item"]))
            total = len(ordered)
            sliced = ordered[:limit]
            return {"select": "candidates", "items": sliced, "count": len(sliced), "total": total}

        seen_ids = set()
        terminal_nodes = []
        for p in frontier:
            nid = p["nodes"][-1]
            if nid not in seen_ids:
                seen_ids.add(nid)
                terminal_nodes.append(graph.node(nid))
        terminal_nodes.sort(key=lambda n: n.id)
        total = len(terminal_nodes)

        if select == "count":
            return {"select": "count", "count": total, "total": total}

        sliced = [_node_view(n) for n in terminal_nodes[:limit]]
        return {"select": "nodes", "items": sliced, "count": len(sliced), "total": total}
