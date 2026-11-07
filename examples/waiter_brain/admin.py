"""Admin API: CRUD over the brain's neurons and synapses, plus the orchestrator.

Every request needs ``Authorization: Bearer <admin token>``; without a configured
token the admin API is disabled. Customers use the same server, so this is not optional.

    GET    /admin/nodes?type=&layer=&limit=        list neurons
    POST   /admin/nodes          {id, type, layer, props}
    GET    /admin/nodes/<id>                       a neuron, its synapses, tier (active/cold), activity
    PATCH  /admin/nodes/<id>     {props: {k: v | null}}     null removes the property
    DELETE /admin/nodes/<id>?cascade=true

    GET    /admin/edges?src=&rel=&dst=&layer=      list synapses
    POST   /admin/edges          {src, rel, dst, layer, weight, props}
    PATCH  /admin/edges          {src, rel, dst, layer, weight?, props?}
    DELETE /admin/edges?src=&rel=&dst=&layer=

    POST   /admin/visits/<id>/recall               bring a stored-away visit back
    POST   /admin/visits/<id>/forget               erase a visit (GDPR); what was learned stays
    GET    /admin/awareness                        the brain's report on its own knowledge
    POST   /admin/cycle                            run the orchestrator now
"""

import re
import secrets
import urllib.parse

from .graph import LAYERS, LEARNED, LEARNED_MAX, LEARNED_MIN, ProtectedError, ReferencedError, edge_key

ID = re.compile(r"^[\w:.\-]{1,200}$")


class ApiError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _node(n):
    return {"id": n.id, "type": n.type, "layer": n.layer, "props": n.props, "created_at": n.created_at}


def _edge(e):
    return {"src": e.src, "rel": e.rel, "dst": e.dst, "layer": e.layer, "weight": e.weight,
            "props": e.props, "updated_at": e.updated_at, "count": e.count}


def _valid_id(value, what):
    if not isinstance(value, str) or not ID.match(value):
        raise ApiError(400, f"invalid {what}")
    return value


def _layer(value):
    if value not in LAYERS:
        raise ApiError(400, f"layer must be one of {', '.join(LAYERS)}")
    return value


def _weight(value, layer):
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ApiError(400, "weight must be a number")
    return max(LEARNED_MIN, min(LEARNED_MAX, float(value))) if layer == LEARNED else float(value)


def _props(value):
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ApiError(400, "props must be an object")
    return value


def _edge_ref(src):
    keys = ("src", "rel", "dst", "layer")
    if any(not src.get(k) for k in keys):
        raise ApiError(400, "src, rel, dst and layer are required")
    return (_valid_id(src["src"], "src"), _valid_id(src["rel"], "rel"), _valid_id(src["dst"], "dst"),
            _layer(src["layer"]))


def authorized(headers, token):
    if not token:
        raise ApiError(403, "admin API disabled: start the server with --admin-token")
    given = headers.get("Authorization", "")
    if not secrets.compare_digest(given.encode(), f"Bearer {token}".encode()):
        raise ApiError(401, "missing or wrong admin token")


def handle(method, path, body, waiter, orchestrator):
    """Route one admin request. Returns (status, payload)."""
    g = waiter.g
    url = urllib.parse.urlparse(path)
    q = {k: v[0] for k, v in urllib.parse.parse_qs(url.query).items()}
    parts = url.path.strip("/").split("/")[1:]  # drop "admin"

    with g.lock:
        if parts == ["nodes"] and method == "GET":
            limit = int(q.get("limit", "100")) if q.get("limit", "100").isdigit() else 100
            found = g.find(type=q.get("type"), layer=q.get("layer"))
            return 200, {"nodes": [_node(n) for n in sorted(found, key=lambda n: n.id)[:limit]], "total": len(found)}

        if parts == ["nodes"] and method == "POST":
            nid = _valid_id(body.get("id"), "id")
            if g.node(nid):
                raise ApiError(409, f"{nid} already exists")
            _valid_id(body.get("type"), "type")
            n = g.add_node(nid, body["type"], _layer(body.get("layer")), **_props(body.get("props")))
            return 201, _node(n)

        if len(parts) == 2 and parts[0] == "nodes":
            nid = _valid_id(parts[1], "id")
            if method == "GET":
                tier, n = orchestrator.lookup(nid) if orchestrator else ("active" if g.node(nid) else None, g.node(nid))
                if n is None:
                    raise ApiError(404, f"no neuron {nid}")
                if tier == "cold":
                    return 200, {"tier": "cold", "node": n, "hint": "POST /admin/visits/<visit>/recall to restore it"}
                last, uses = g.activity.get(nid, (None, 0))
                return 200, {"tier": "active", "node": _node(n), "out": [_edge(e) for e in g.out(nid)],
                             "in": [_edge(e) for e in g.inn(nid)], "activity": {"last_used": last, "uses": uses}}
            if g.node(nid) is None:
                raise ApiError(404, f"no neuron {nid}")
            if method == "PATCH":
                props = _props(body.get("props"))
                removed = [k for k, v in props.items() if v is None]
                kept = {k: v for k, v in props.items() if v is not None}
                if kept:
                    g.set_props(nid, **kept)
                if removed:
                    g.unset_props(nid, *removed)
                return 200, _node(g.node(nid))
            if method == "DELETE":
                try:
                    g.delete_node(nid, cascade=q.get("cascade") == "true")
                except ReferencedError as exc:
                    raise ApiError(409, str(exc))
                except ProtectedError as exc:
                    raise ApiError(409, str(exc))
                return 200, {"deleted": nid}

        if parts == ["edges"]:
            if method == "GET":
                found = [e for e in g.edges.values()
                         if all(q.get(k) in (None, getattr(e, k)) for k in ("src", "rel", "dst", "layer"))]
                return 200, {"edges": [_edge(e) for e in sorted(found, key=lambda e: (e.src, e.rel, e.dst))]}
            ref = _edge_ref(q if method == "DELETE" else body)
            exists = g.edge(*ref) is not None
            if method == "POST":
                if exists:
                    raise ApiError(409, f"{edge_key(*ref)} already exists")
                for end in (ref[0], ref[2]):
                    if g.node(end) is None:
                        raise ApiError(404, f"no neuron {end}")
                weight = _weight(body.get("weight", 1.0), ref[3])
                return 201, _edge(g.add_edge(*ref, weight=weight, **_props(body.get("props"))))
            if not exists:
                raise ApiError(404, f"no synapse {edge_key(*ref)}")
            if method == "PATCH":
                g.update_edge(*ref, weight=_weight(body.get("weight"), ref[3]), **_props(body.get("props")))
                return 200, _edge(g.edge(*ref))
            if method == "DELETE":
                g.delete_edge(*ref)
                return 200, {"deleted": edge_key(*ref)}

        if len(parts) == 3 and parts[0] == "visits" and method == "POST" and orchestrator:
            vid = _valid_id(parts[1], "visit id")
            try:
                if parts[2] == "recall":
                    return 200, {"recalled": orchestrator.recall(vid), "visit": vid}
                if parts[2] == "forget":
                    orchestrator.forget_visit(vid)
                    return 200, {"forgotten": vid}
            except KeyError:
                raise ApiError(404, f"no visit {vid}")
            except ValueError as exc:
                raise ApiError(409, str(exc))

        if parts == ["awareness"] and method == "GET" and orchestrator:
            return 200, orchestrator.awareness()
        if parts == ["cycle"] and method == "POST" and orchestrator:
            return 200, orchestrator.cycle()

    raise ApiError(404, "not found")
