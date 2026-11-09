"""Domain packs: a domain's declarations as one JSON file, loaded into a running brain through its admin API.

The brain holds no business knowledge. A pack brings what a domain declares (facts and their synapses, constraints,
signals, consult catalogues and the consult learn policy) and :func:`load` sends it through the admin routes after
the server has started, so every declaration passes the same validation as one made by hand. Everything else the brain
knows it learns from interactions.

A pack is ``{"schema": "neurons.pack/1", "id", "version", "description"?, "facts"?, "synapses"?, "constraints"?,
"signals"?, "catalogues"?, "learn_policy"?, "protect"?, "checks"?}``:

- ``facts``: ``[{"id", "type", "props"?, "keep"?, "mint"?}]``; ``keep`` names props the running application owns
  (counters, state: a load never sets, changes or unsets them), ``mint`` names secrets the brain makes once (a random
  token when absent, never changed after); neither is written in the pack, compared or exported;
- ``synapses``: ``[{"src", "rel", "dst", "weight"?, "props"?}]`` between facts of the pack;
- ``constraints``: ``[{"id", "shape", "owner"?, ...}]`` in the constraint/v1 form (``owner`` defaults to
  ``usecase:<pack id>``), each one this engine enforces (one it would store unenforced is refused);
  ``signals``: ``[{"id", "on", "relation", "delta", "src"?, "src_where"?, "dst_where"?, "record"?, "where"?}]``
  (``on`` one of accepted, rejected, committed, co_committed, recorded; see ``neurons.episodes``);
- ``catalogues``: ``{name: {"items", "links"?, "rules"?, "names"?}}`` for consult ``check``;
- ``learn_policy``: what consult may learn and serve (see ``neurons.consult``);
- ``protect``: ``{"types"?, "relations"?}``: a fact of a protected type can't be deleted while a protected relation
  links it. The brain protects the union over every loaded pack (and what its owner protects itself), after each load
  and whenever a brain directory is opened.
- ``checks``: ``[{"id", "type", "any": [{"path": [rel, ...]} | {"prop": {name: value}}], "level"?}]``: coverage
  before go-live, read from the pack alone: every fact of ``type`` must satisfy one entry of ``any`` (a ``path``: the
  pack's synapses, followed from the fact through those relations in order, reach a fact; a ``prop``: its declared
  props hold exactly those values). ``level`` ``refuse`` (the default) makes :func:`validate` refuse the pack, naming
  the failing facts; ``warn`` lists them under ``warnings`` in what :func:`plan`, :func:`load`, :func:`apply` and
  :func:`check` return. Checks are part of the content and are kept in the manifest, so :func:`export` writes them.

Ownership. A brain keeps one manifest per loaded pack: the FACT neuron ``pack:<id>`` naming everything the pack
declared. A pack may not declare what another pack owns, and may only take over a declaration nobody owns with
``adopt``. A fact a new version no longer declares is removed, or retired when it has history (learned or episodic
synapses touch it): it stays, as it was plus ``retired: true``, owned by the pack, until a version declares it again.
Loading again with identical content writes nothing. :func:`plan` lists what :func:`load` would do and writes
nothing; :func:`load` refuses the whole plan when it holds a refusal. Changing or removing a rule (an enforced
constraint, a catalogue, a catalogue rule, the learn policy, a protected type or relation) needs
``allow_rule_changes``, so a new version can't weaken one silently. :func:`export` writes a pack's declarations
back out, never what was learned. :func:`check` loads a pack into a throwaway in-memory brain, holding every body to
a server's size limit as a load over HTTP would.

In this process. :class:`LocalAdmin` is :class:`Admin` for a brain held in this process: it dispatches through the
server's own routes and ``op_*`` handlers, so :func:`apply` (``load`` through it) validates every declaration exactly
as over HTTP, with no socket and no token. The command line's ``--dir PATH`` opens a brain directory that way instead
of ``--url``/``--brain`` (``plan`` and ``export`` refuse a directory that doesn't exist; only ``load`` starts a
brain), and ``python -m neurons.server`` and ``python -m neurons.mcp`` take ``--pack FILE``
(repeatable), ``--adopt`` and ``--allow-rule-changes`` to load packs after the brain opens and before serving.

Exit codes of the command line: 0 done, 1 the plan holds refusals (nothing was written), 2 the pack, the brain or the
connection refused (``PackError``), 3 anything unexpected.

Run::

    python -m neurons.pack check my-domain.json
    python -m neurons.pack plan my-domain.json --url http://localhost:8000 --brain demo
    python -m neurons.pack load my-domain.json --url http://localhost:8000 --brain demo
    python -m neurons.pack export my-domain --url http://localhost:8000 --brain demo > my-domain.json
    python -m neurons.pack load my-domain.json --dir ./brain
    python -m neurons.server --brain ./brain --pack my-domain.json

With ``--url`` the admin token comes from ``NEURONS_ADMIN_TOKEN``. Standard library only.
"""

import argparse
import copy
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

SCHEMA = "neurons.pack/1"
MANIFEST_TYPE = "neurons_pack"  # neurons.episodes.PACK_MANIFEST: a recorded signal never teaches it
ADMIN_ENV = "NEURONS_ADMIN_TOKEN"
SECTIONS = ("facts", "synapses", "constraints", "signals", "catalogues", "learn_policy", "protect", "checks")
PACK_ID = re.compile(r"[a-z0-9][a-z0-9_.-]{0,63}")
KINDS = ("fact", "synapse", "constraint", "signal", "catalogue", "learn_policy", "protect", "checks")
CHECK_LEVELS = ("refuse", "warn")
MAX_LISTED = 10  # failing fact ids a check's message names before it only counts the rest


class PackError(ValueError):
    """A pack refused: ``code`` is ``invalid`` (the file), ``refused`` (the plan), ``failed`` (the brain refused a
    declaration while loading) or ``unreachable``."""

    def __init__(self, code, message, details=None):
        super().__init__(message)
        self.code = code
        self.details = details or []


# ---------------------------------------------------------------------- the file


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _text(value, what):
    if not isinstance(value, str) or not value or len(value) > 200 or not value.isprintable() \
            or any(c.isspace() for c in value):
        raise PackError("invalid", f"{what} must be 1 to 200 printable characters without spaces")
    return value


def _list(pack, section):
    value = pack.get(section, [])
    if not isinstance(value, list):
        raise PackError("invalid", f"'{section}' must be a list")
    for entry in value:
        if not isinstance(entry, dict):
            raise PackError("invalid", f"every entry of '{section}' must be an object")
    return value


def _rule_id(value, kind):
    _text(value, f"a {kind}'s id")
    return value if value.startswith(f"{kind}:") else f"{kind}:{value}"


def validate(pack):
    """The pack, normalised (full rule ids, default owners): structure only; the brain validates each declaration."""
    if not isinstance(pack, dict):
        raise PackError("invalid", "a pack is a JSON object")
    unknown = sorted(set(pack) - {"schema", "id", "version", "description"} - set(SECTIONS))
    if unknown:
        raise PackError("invalid", f"unknown pack field(s): {', '.join(unknown)}")
    if pack.get("schema") != SCHEMA:
        raise PackError("invalid", f"'schema' must be {SCHEMA!r}")
    pid = pack.get("id")
    if not isinstance(pid, str) or not PACK_ID.fullmatch(pid):
        raise PackError("invalid", "'id' must be 1 to 64 lower-case letters, digits, '.', '_' or '-'")
    _text(pack.get("version"), "'version'")
    out = {"schema": SCHEMA, "id": pid, "version": pack["version"]}
    if "description" in pack:
        if not isinstance(pack["description"], str):
            raise PackError("invalid", "'description' must be text")
        out["description"] = pack["description"]

    facts, seen = [], set()
    for f in _list(pack, "facts"):
        if set(f) - {"id", "type", "props", "keep", "mint"}:
            raise PackError("invalid", "a fact is {id, type, props?, keep?, mint?}")
        fid = _text(f.get("id"), "a fact's id")
        if fid.startswith("pack:"):
            raise PackError("invalid", f"{fid!r}: ids starting with 'pack:' are the manifests'")
        if "|" in fid:
            raise PackError("invalid", f"{fid!r}: a fact id can't contain '|'")
        if fid in seen:
            raise PackError("invalid", f"fact {fid!r} is declared twice")
        seen.add(fid)
        props = f.get("props", {})
        if not isinstance(props, dict):
            raise PackError("invalid", f"fact {fid!r}: 'props' must be an object")
        kind = _text(f.get("type"), f"fact {fid!r}'s type")
        if kind == MANIFEST_TYPE:
            raise PackError("invalid", f"fact {fid!r}: the type {MANIFEST_TYPE!r} is the manifests'")
        entry = {"id": fid, "type": kind, "props": props}
        for key in ("keep", "mint"):
            names = f.get(key, [])
            if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names) \
                    or len(set(names)) != len(names):
                raise PackError("invalid", f"fact {fid!r}: {key!r} must be a list of distinct non-empty prop names")
            if set(names) & set(props):
                raise PackError("invalid", f"fact {fid!r}: {key!r} can't name a prop the pack declares")
            if names:
                entry[key] = list(names)
        if set(entry.get("keep", [])) & set(entry.get("mint", [])):
            raise PackError("invalid", f"fact {fid!r}: 'keep' and 'mint' can't name the same prop")
        facts.append(entry)
    out["facts"] = facts

    synapses, keys = [], set()
    for s in _list(pack, "synapses"):
        if set(s) - {"src", "rel", "dst", "weight", "props"}:
            raise PackError("invalid", "a synapse is {src, rel, dst, weight?, props?}")
        src, rel, dst = (_text(s.get(k), f"a synapse's {k}") for k in ("src", "rel", "dst"))
        if "|" in rel:
            raise PackError("invalid", f"synapse {src} -{rel}-> {dst}: a relation can't contain '|'")
        for end in (src, dst):
            if end not in seen:
                raise PackError("invalid", f"synapse {src} -{rel}-> {dst}: {end!r} is not a fact of the pack")
        key = f"{src}|{rel}|{dst}"
        if key in keys:
            raise PackError("invalid", f"synapse {src} -{rel}-> {dst} is declared twice")
        keys.add(key)
        weight = s.get("weight", 1.0)
        if isinstance(weight, bool) or not isinstance(weight, (int, float)):
            raise PackError("invalid", f"synapse {src} -{rel}-> {dst}: 'weight' must be a number")
        props = s.get("props", {})
        if not isinstance(props, dict):
            raise PackError("invalid", f"synapse {src} -{rel}-> {dst}: 'props' must be an object")
        synapses.append({"src": src, "rel": rel, "dst": dst, "weight": float(weight), "props": props})
    out["synapses"] = synapses

    for section, kind in (("constraints", "constraint"), ("signals", "signal")):
        entries, ids = [], set()
        for entry in _list(pack, section):
            nid = _rule_id(entry.get("id"), kind)
            if nid in ids:
                raise PackError("invalid", f"{kind} {nid!r} is declared twice")
            ids.add(nid)
            entry = dict(entry, id=nid)
            if kind == "constraint":
                entry.setdefault("owner", f"usecase:{pid}")
            entries.append(entry)
        out[section] = entries

    catalogues = pack.get("catalogues", {})
    if not isinstance(catalogues, dict):
        raise PackError("invalid", "'catalogues' must be an object of name: catalogue")
    out["catalogues"] = {}
    for name, cat in catalogues.items():
        _text(name, "a catalogue's name")
        if not isinstance(cat, dict) or "items" not in cat or set(cat) - {"items", "links", "rules", "names"}:
            raise PackError("invalid", f"catalogue {name!r} is {{items, links?, rules?, names?}}")
        out["catalogues"][name] = cat

    if "learn_policy" in pack:
        if not isinstance(pack["learn_policy"], dict):
            raise PackError("invalid", "'learn_policy' must be an object")
        out["learn_policy"] = pack["learn_policy"]

    if "protect" in pack:
        protect = pack["protect"]
        if not isinstance(protect, dict) or set(protect) - {"types", "relations"}:
            raise PackError("invalid", "'protect' is {types?, relations?}")
        out["protect"] = {}
        for key in ("types", "relations"):
            values = protect.get(key, [])
            if not isinstance(values, list) or not all(isinstance(v, str) and v for v in values):
                raise PackError("invalid", f"'protect.{key}' must be a list of non-empty strings")
            out["protect"][key] = sorted(set(values))

    if "checks" in pack:
        out["checks"] = _checks(pack["checks"])
    refused = [message for level, message in coverage(out) if level == "refuse"]
    if refused:
        raise PackError("invalid", f"{len(refused)} check(s) failed: {'; '.join(refused)}", refused)
    return out


def _scalar(value):
    return value is None or isinstance(value, (str, bool, int, float))


def _checks(value):
    """The ``checks`` section, normalised (``level`` filled in): structure only, see :func:`coverage`."""
    if not isinstance(value, list):
        raise PackError("invalid", "'checks' must be a list")
    out, ids = [], set()
    for c in value:
        if not isinstance(c, dict) or set(c) - {"id", "type", "any", "level"}:
            raise PackError("invalid", "a check is {id, type, any, level?}")
        cid = _text(c.get("id"), "a check's id")
        if cid in ids:
            raise PackError("invalid", f"check {cid!r} is declared twice")
        ids.add(cid)
        kind = _text(c.get("type"), f"check {cid!r}'s type")
        level = c.get("level", "refuse")
        if level not in CHECK_LEVELS:
            raise PackError("invalid", f"check {cid!r}: 'level' must be one of {', '.join(CHECK_LEVELS)}")
        entries = c.get("any")
        if not isinstance(entries, list) or not entries:
            raise PackError("invalid", f"check {cid!r}: 'any' must be a non-empty list")
        normal = []
        for e in entries:
            if isinstance(e, dict) and set(e) == {"path"}:
                path = e["path"]
                if not isinstance(path, list) or not path:
                    raise PackError("invalid", f"check {cid!r}: a 'path' is a non-empty list of relations")
                normal.append({"path": [_text(rel, f"check {cid!r}: a path's relation") for rel in path]})
            elif isinstance(e, dict) and set(e) == {"prop"}:
                props = e["prop"]
                if not isinstance(props, dict) or not props or not all(
                        isinstance(k, str) and k and _scalar(v) for k, v in props.items()):
                    raise PackError("invalid", f"check {cid!r}: a 'prop' is a non-empty object of prop name: "
                                    "JSON scalar")
                normal.append({"prop": dict(props)})
            else:
                raise PackError("invalid", f"check {cid!r}: every entry of 'any' is {{path}} or {{prop}}")
        out.append({"id": cid, "type": kind, "any": normal, "level": level})
    return out


def coverage(pack):
    """The checks a normalised pack fails, as ``[(level, message)]``: for each check, the facts of its type that
    satisfy none of its ``any`` entries. A ``path`` entry is satisfied when the pack's own synapses, followed from the
    fact through its relations in order, reach at least one fact; a ``prop`` entry when the fact's declared props
    hold exactly those values. Nothing but the pack is read."""
    out_edges = {}
    for s in pack.get("synapses", []):
        out_edges.setdefault((s["src"], s["rel"]), []).append(s["dst"])
    props = {f["id"]: f["props"] for f in pack.get("facts", [])}

    def reaches(fid, path):
        here = {fid}
        for rel in path:
            here = {dst for src in here for dst in out_edges.get((src, rel), [])}
            if not here:
                return False
        return True

    def satisfies(fid, entry):
        if "path" in entry:
            return reaches(fid, entry["path"])
        held = props[fid]
        return all(k in held and isinstance(held[k], bool) == isinstance(v, bool) and held[k] == v
                   for k, v in entry["prop"].items())

    failures = []
    for c in pack.get("checks", []):
        failing = [f["id"] for f in pack.get("facts", []) if f["type"] == c["type"]
                   and not any(satisfies(f["id"], e) for e in c["any"])]
        if failing:
            listed = ", ".join(failing[:MAX_LISTED])
            more = f" and {len(failing) - MAX_LISTED} more" if len(failing) > MAX_LISTED else ""
            failures.append((c["level"], f"check {c['id']!r}: {len(failing)} fact(s) of type {c['type']!r} satisfy "
                                         f"none of its entries: {listed}{more}"))
    return failures


def check_warnings(pack):
    """The messages of the checks at level ``warn`` a normalised pack fails (see :func:`coverage`)."""
    return [message for level, message in coverage(pack) if level == "warn"]


def content_hash(pack):
    """Identifies the pack's content: a pack loaded again with the same hash writes nothing."""
    body = {k: v for k, v in pack.items() if k != "description"}
    return hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()[:32]


def catalogue_version(pack, name):
    """The version a pack's catalogue is declared with: its content's digest, so an unchanged catalogue is not
    rebuilt and a changed one is."""
    cat = pack["catalogues"][name]
    return "pack-" + hashlib.sha256(_canonical(cat).encode("utf-8")).hexdigest()[:24]


# ---------------------------------------------------------------------- the brain


class Admin:
    """The admin routes of one brain (``url`` its server's origin, ``brain`` its name, ``token`` the admin token)."""

    def __init__(self, url, brain, token, timeout=30.0):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.path not in ("", "/"):
            raise PackError("invalid", "the url must be an http(s) origin such as http://localhost:8000")
        if not token:
            raise PackError("invalid", f"the admin token is required (set {ADMIN_ENV})")
        self.base = f"{parsed.scheme}://{parsed.netloc}/v1/brains/{urllib.parse.quote(brain, safe='')}/admin"
        self.token = token
        self.timeout = timeout

    def call(self, method, path, body=None, missing_ok=False):
        """The JSON reply, or None for a 404 when ``missing_ok``; any other refusal raises ``PackError``."""
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method, headers={
            "Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8") or "null")
        except urllib.error.HTTPError as exc:
            if exc.code == 404 and missing_ok:
                return None
            try:
                detail = json.loads(exc.read().decode("utf-8"))
            except ValueError:
                detail = {}
            raise PackError("failed", f"{method} {path}: {exc.code} {detail.get('error') or detail.get('code') or ''}"
                            .rstrip(), [detail]) from None
        except (urllib.error.URLError, OSError) as exc:
            raise PackError("unreachable", f"the brain is unreachable: {getattr(exc, 'reason', exc)}") from None


class LocalAdmin:
    """The admin routes of a brain held in this process (``graph``, served as ``name``), with :class:`Admin`'s
    interface: every call goes through the server's own routes and ``op_*`` handler, so a declaration passes
    exactly the validation it would over HTTP, without a socket or a token. Each call waits up to ``lock_timeout``
    seconds for the brain's lock. Replies are copies: the caller never holds the graph's own objects. With
    ``max_body`` (bytes), a body longer than that is refused with 413 as a server refuses it (``neurons.server``'s
    ``MAX_BODY``); without, any size goes through."""

    def __init__(self, graph, name="local", lock_timeout=30.0, max_body=None):
        from .server import Api

        if not isinstance(name, str) or not name:
            raise PackError("invalid", "the brain's name must be non-empty text")
        self.api = Api(graph, name, lock_timeout)
        self.max_body = max_body
        self.base = f"/v1/brains/{urllib.parse.quote(name, safe='')}/admin"

    def call(self, method, path, body=None, missing_ok=False):
        """The JSON reply, or None for a 404 when ``missing_ok``; any other refusal raises ``PackError``."""
        from .server import ApiError, Request

        raw = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else b""
        route, _, query = path.partition("?")
        full = self.base + route
        line = {"brain": self.api.name, "episode": None, "op": None, "replayed": False}
        try:
            if self.max_body is not None and len(raw) > self.max_body:
                raise ApiError(413, "too_large", f"the body is {len(raw)} bytes; at most {self.max_body} are accepted")
            op, args = self.api.route(method, full)
            line["op"] = op
            handler = getattr(self.api, "op_" + op.replace(".", "_"))
            _status, payload = handler(Request(raw, query, {}, line, method, full), *args)
        except ApiError as exc:
            if exc.status == 404 and missing_ok:
                return None
            detail = {"error": str(exc), "code": exc.code, **exc.extra}
            raise PackError("failed", f"{method} {path}: {exc.status} {detail.get('error') or detail.get('code') or ''}"
                            .rstrip(), [detail]) from None
        return json.loads(json.dumps(payload, ensure_ascii=False))


def _q(value):
    return urllib.parse.quote(value, safe="")


def _manifests(admin):
    """The loaded packs' manifests by pack id: only ``pack:<id>`` facts that name their own id and own a map; any
    other fact of the manifests' type is ignored (a pack can't declare one, see :func:`validate`)."""
    listed = admin.call("GET", f"/facts?type={MANIFEST_TYPE}&limit=1000")
    out = {}
    for f in listed["facts"]:
        props = f.get("props") or {}
        pid = props.get("pack")
        if f["id"] == f"pack:{pid}" and isinstance(props.get("owns"), dict):
            out[pid] = props
    return out


def _protected(props):
    """The types and relations a manifest's ``protect`` names (empty sets for anything malformed)."""
    protect = props.get("protect")
    if not isinstance(protect, dict):
        return set(), set()
    return tuple({v for v in (protect.get(key) if isinstance(protect.get(key), list) else [])
                  if isinstance(v, str) and v} for key in ("types", "relations"))


def apply_protection(graph):
    """Make ``graph.protected_types`` and ``graph.protected_relations`` the union of what every loaded pack's
    manifest protects and what the graph's owner protects itself (given to the ``Graph``, or set on it before or
    since: an owner's assignment replaces only its own part, see ``Graph.set_pack_protection``). The brain calls it
    whenever a manifest is written or deleted, and ``neurons.store.open_brain`` after its replay."""
    with graph.lock:
        types, relations = set(), set()
        for n in graph.find(type=MANIFEST_TYPE, layer="fact"):
            pid = n.props.get("pack")
            if n.id == f"pack:{pid}" and isinstance(n.props.get("owns"), dict):
                t, r = _protected(n.props)
                types |= t
                relations |= r
        graph.set_pack_protection(types, relations)


def _owner_of(manifests, kind, nid):
    """The pack that owns ``nid``, or is about to (a load of it that stopped halfway), or None."""
    for pid, manifest in manifests.items():
        if nid in manifest["owns"].get(kind, []) or nid in (manifest.get("pending") or {}).get(kind, []):
            return pid
    return None


def _same(wanted, existing, added=()):
    """True when the brain holds exactly the declaration: every field the pack declares, and no other field than
    those the brain adds itself (``added``, compared only when the pack declares them). A field that is None counts
    as absent on both sides."""
    want = {k: v for k, v in wanted.items() if v is not None}
    have = {k: v for k, v in existing.items() if v is not None and (k not in added or k in want)}
    return want == have


def plan(pack, admin, adopt=False, allow_rule_changes=False):
    """What :func:`load` would do: ``{"pack", "version", "hash", "steps", "refusals"}``. Nothing is written.

    A step is ``{"do": create|replace|remove|retire|keep, "kind", "id"}``. A fact the new version no longer declares
    is retired rather than removed when it has history (learned or episodic synapses touch it): it stays, marked
    ``retired``, still owned by the pack. A refusal names a declaration the pack may not make: one another pack owns,
    one nobody owns (without ``adopt``), a fact it would remove that something else still links to, a constraint
    this engine would store without enforcing it, or (without ``allow_rule_changes``) a change to the rules: an
    enforced constraint replaced or removed, a catalogue rule changed or dropped, a catalogue or the learn policy
    changed or removed, a type or relation no longer protected. Loading the same content again is answered from the
    manifest's hash: changes made to the brain by hand are not looked for. A fact's ``keep`` and ``mint`` props are
    not compared."""
    from .episodes import _enforced_by, _rule

    pack = validate(pack)
    pid, digest = pack["id"], content_hash(pack)
    manifests = _manifests(admin)
    previous = manifests.get(pid)
    result = {"pack": pid, "version": pack["version"], "hash": digest, "steps": [], "refusals": [],
              "warnings": check_warnings(pack)}
    if previous is not None and previous.get("hash") == digest:
        return result
    owned = dict(previous["owns"]) if previous else {}
    if previous is not None and previous.get("pending"):
        # A load that stopped halfway: what it was about to declare is this pack's too.
        for kind, ids in previous["pending"].items():
            owned[kind] = sorted(set(owned.get(kind, [])) | set(ids))
    steps, refusals = result["steps"], result["refusals"]

    def claim(kind, nid, exists):
        other = _owner_of({k: v for k, v in manifests.items() if k != pid}, kind, nid)
        if other is not None:
            refusals.append(f"{kind} {nid!r} belongs to pack {other!r}")
        elif exists and nid not in owned.get(kind, []) and not adopt:
            refusals.append(f"{kind} {nid!r} exists and no pack owns it: load with adopt to take it over")

    for f in pack["facts"]:
        existing = admin.call("GET", f"/facts/{_q(f['id'])}", missing_ok=True)
        claim("fact", f["id"], existing is not None)
        spare = set(f.get("keep", [])) | set(f.get("mint", []))
        same = existing is not None and existing["type"] == f["type"] \
            and {k: v for k, v in existing["props"].items() if k not in spare} == f["props"] \
            and all(m in existing["props"] for m in f.get("mint", []))
        steps.append({"do": "keep" if same else ("replace" if existing else "create"), "kind": "fact", "id": f["id"]})
    out_edges = {}
    for s in pack["synapses"]:
        if s["src"] not in out_edges:
            read = admin.call("GET", f"/facts/{_q(s['src'])}", missing_ok=True)
            out_edges[s["src"]] = {(e["rel"], e["dst"]): e for e in (read or {}).get("out", [])}
        existing = out_edges[s["src"]].get((s["rel"], s["dst"]))
        key = f"{s['src']}|{s['rel']}|{s['dst']}"
        claim("synapse", key, existing is not None)
        same = existing is not None and existing["weight"] == s["weight"] and existing["props"] == s["props"]
        steps.append({"do": "keep" if same else ("replace" if existing else "create"), "kind": "synapse", "id": key})
    rules = {c["id"]: c for c in admin.call("GET", "/constraints")["constraints"]}
    for c in pack["constraints"]:
        existing = rules.get(c["id"])
        claim("constraint", c["id"], existing is not None)
        try:  # the props the brain would store, and whether it would evaluate them
            stored = _rule(c.get("shape"), c.get("paths"), c.get("record"),
                           {k: v for k, v in c.items() if k not in ("id", "shape", "paths", "record")})
        except (TypeError, ValueError):
            stored = None  # the brain refuses it when it is loaded
        if stored is not None and not _enforced_by(stored):
            refusals.append(f"constraint {c['id']!r} would not be enforced: this engine does not evaluate it")
        same = existing is not None and _same(c, existing, added=("enforced",))
        steps.append({"do": "keep" if same else ("replace" if existing else "create"), "kind": "constraint",
                      "id": c["id"]})
        if existing is not None and not same and existing.get("enforced", True) and not allow_rule_changes:
            refusals.append(f"constraint {c['id']!r} is enforced and would change: load with allow_rule_changes")
    signals = {s["id"]: s for s in admin.call("GET", "/signals")["signals"]}
    for s in pack["signals"]:
        existing = signals.get(s["id"])
        claim("signal", s["id"], existing is not None)
        same = existing is not None and _same(s, existing)
        steps.append({"do": "keep" if same else ("replace" if existing else "create"), "kind": "signal",
                      "id": s["id"]})
    for name, cat in pack["catalogues"].items():
        existing = admin.call("GET", f"/consult/catalogues/{_q(name)}", missing_ok=True)
        claim("catalogue", name, existing is not None)
        same = existing is not None and existing.get("version") == catalogue_version(pack, name)
        steps.append({"do": "keep" if same else ("replace" if existing else "create"), "kind": "catalogue",
                      "id": name})
        if existing is not None and not allow_rule_changes:
            # What makes an item allowed that wasn't: a link dropped, or an item said to have data that had none.
            links = {tuple(link) for link in cat.get("links", [])}
            dropped = [link for link in existing.get("links", []) if tuple(link) not in links]
            if dropped:
                refusals.append(f"catalogue {name!r} would drop {len(dropped)} link(s), such as "
                                f"{' -'.join(dropped[0][:2])}-> {dropped[0][2]}: load with allow_rule_changes")
            names = {(ref, n) for ref, spellings in (cat.get("names") or {}).items() for n in spellings}
            lost = sorted((ref, n) for ref, spellings in (existing.get("names") or {}).items() for n in spellings
                          if (ref, n) not in names)
            if lost:
                refusals.append(f"catalogue {name!r} would drop {len(lost)} name(s), such as {lost[0][1]!r} of "
                                f"{lost[0][0]!r}: load with allow_rule_changes")
            for ref, spec in cat.get("items", {}).items():
                before = existing.get("items", {}).get(ref)
                if before is not None and before.get("known") is False and (spec or {}).get("known", True):
                    refusals.append(f"catalogue {name!r} would say {ref!r} has data it didn't have: load with "
                                    "allow_rule_changes")
            declared = {r.get("name"): dict(r, unknown=r.get("unknown", "unsafe"),
                                            paths=[list(x) for x in r.get("paths", [])])
                        for r in cat.get("rules", [])}
            for rule in existing.get("rules", []):
                if rule["name"] not in declared:
                    refusals.append(f"catalogue {name!r} would lose its rule {rule['name']!r}: load with "
                                    "allow_rule_changes")
                elif declared[rule["name"]] != rule:
                    refusals.append(f"catalogue {name!r} would change its rule {rule['name']!r}: load with "
                                    "allow_rule_changes")
    if "learn_policy" in pack:
        existing = admin.call("GET", "/consult/policy", missing_ok=True)
        if existing is not None and existing.get("owner") not in (None, f"pack:{pid}"):
            refusals.append(f"learn_policy belongs to {existing['owner']!r}")
        same = existing is not None and existing.get("policy") == pack["learn_policy"]
        steps.append({"do": "keep" if same else "replace" if existing else "create", "kind": "learn_policy",
                      "id": "learn_policy"})
        if existing is not None and not same and not allow_rule_changes:
            refusals.append("learn_policy would change: load with allow_rule_changes")
    before, after = (previous or {}).get("protect"), pack.get("protect")
    if before is not None or after is not None:
        steps.append({"do": "keep" if before == after else "create" if before is None else
                      "remove" if after is None else "replace", "kind": "protect", "id": "protect"})
        old, new = _protected(previous or {}), _protected(pack)
        dropped = [f"type {t!r}" for t in sorted(old[0] - new[0])] + \
                  [f"relation {r!r}" for r in sorted(old[1] - new[1])]
        if dropped and not allow_rule_changes:
            refusals.append(f"protect would stop protecting {', '.join(dropped)}: load with allow_rule_changes")
    before, after = (previous or {}).get("checks"), pack.get("checks")
    if before is not None or after is not None:
        steps.append({"do": "keep" if before == after else "create" if before is None else
                      "remove" if after is None else "replace", "kind": "checks", "id": "checks"})

    wanted = {"fact": {f["id"] for f in pack["facts"]},
              "synapse": {f"{s['src']}|{s['rel']}|{s['dst']}" for s in pack["synapses"]},
              "constraint": {c["id"] for c in pack["constraints"]}, "signal": {s["id"] for s in pack["signals"]},
              "catalogue": set(pack["catalogues"]),
              "learn_policy": {"learn_policy"} if "learn_policy" in pack else set()}
    def present(kind, nid):
        if kind == "constraint":
            return nid in rules
        if kind == "signal":
            return nid in signals
        if kind == "catalogue":
            return admin.call("GET", f"/consult/catalogues/{_q(nid)}", missing_ok=True) is not None
        if kind == "learn_policy":
            return admin.call("GET", "/consult/policy", missing_ok=True) is not None
        if kind == "fact":
            return admin.call("GET", f"/facts/{_q(nid)}", missing_ok=True) is not None
        src, rel, dst = nid.split("|")
        read = admin.call("GET", f"/facts/{_q(src)}", missing_ok=True) or {"out": []}
        return any((e["rel"], e["dst"]) == (rel, dst) for e in read["out"])

    # What the previous version (or a load that stopped halfway) declared, this one doesn't, and the brain holds.
    # A fact an earlier version already retired stays retired: nothing to do.
    retired = set((previous or {}).get("retired") or [])
    leaving = {k: [n for n in owned.get(k, []) if n not in wanted[k] and (k != "fact" or n not in retired)
                   and present(k, n)] for k in wanted}
    for kind in ("synapse", "signal", "constraint", "catalogue", "learn_policy"):
        for nid in leaving[kind]:
            steps.append({"do": "remove", "kind": kind, "id": nid})
            enforced = kind == "constraint" and rules.get(nid, {}).get("enforced", True) and nid in rules
            if (enforced or kind in ("catalogue", "learn_policy")) and not allow_rule_changes:
                refusals.append(f"{kind} {nid!r} would be removed: load with allow_rule_changes")
    # A fact with history is retired. One without is removed, and only when nothing but the synapses this pack owns
    # still links to it.
    ours = set(owned.get("synapse", [])) | wanted["synapse"]
    for nid in leaving["fact"]:
        read = _read_with_history(admin, nid)
        if read is None:
            continue
        if read.get("history"):
            steps.append({"do": "retire", "kind": "fact", "id": nid})
            continue
        steps.append({"do": "remove", "kind": "fact", "id": nid})
        links = [f"{nid}|{e['rel']}|{e['dst']}" for e in read.get("out", [])] + \
                [f"{e['src']}|{e['rel']}|{nid}" for e in read.get("in", [])]
        if any(link not in ours for link in links):
            refusals.append(f"fact {nid!r} would be removed but other declarations still link to it")
    return result


def _read_with_history(admin, nid):
    """A fact's read with ``history``, or None when it is gone. A server older than ``history`` refuses the parameter
    (400): its plain read has none, so the fact is removed as such a server always did."""
    try:
        return admin.call("GET", f"/facts/{_q(nid)}?history=true", missing_ok=True)
    except PackError as exc:
        detail = exc.details[0] if exc.details and isinstance(exc.details[0], dict) else {}
        if exc.code != "failed" or ": 400 " not in str(exc) or "history" not in str(detail.get("error", "")):
            raise
    return admin.call("GET", f"/facts/{_q(nid)}", missing_ok=True)


def _owns(pack):
    return {"fact": [f["id"] for f in pack["facts"]],
            "synapse": [f"{s['src']}|{s['rel']}|{s['dst']}" for s in pack["synapses"]],
            "constraint": [c["id"] for c in pack["constraints"]], "signal": [s["id"] for s in pack["signals"]],
            "catalogue": sorted(pack["catalogues"]), "learn_policy": ["learn_policy"] if "learn_policy" in pack else []}


def _fact_body(f):
    """A fact's declaration as the facts route takes it."""
    return {"type": f["type"], "props": f["props"], **{k: f[k] for k in ("keep", "mint") if f.get(k)}}


def load(pack, admin, adopt=False, allow_rule_changes=False):
    """Apply :func:`plan`, or refuse it whole (``PackError`` ``refused``) when it holds a refusal. Before the first
    write the manifest records what the load is about to declare (``pending``); declarations go first, removals and
    retirements next, the final manifest last. A load the brain stops halfway can therefore be loaded again, fixed,
    without ``adopt``. Returns the plan it applied.

    The manifest names what the pack owns (``owns``, retired facts included), the facts it retired (``retired``),
    each fact's ``keep`` and ``mint`` lists (``facts``) and what it protects (``protect``); the brain protects the
    union of every manifest's ``protect``."""
    pack = validate(pack)
    steps = plan(pack, admin, adopt=adopt, allow_rule_changes=allow_rule_changes)
    if steps["refusals"]:
        raise PackError("refused", f"the plan for pack {pack['id']!r} holds {len(steps['refusals'])} refusal(s)",
                        steps["refusals"])
    if not steps["steps"]:
        return steps
    manifest = f"/facts/{_q('pack:' + pack['id'])}"
    previous = _manifests(admin).get(pack["id"]) or {}
    pending = dict(previous.get("pending") or {})
    for kind, ids in _owns(pack).items():
        pending[kind] = sorted(set(pending.get(kind, [])) | set(ids))
    # Until the load ends, the keep and mint props of both versions are spared (an export never shows them): a load
    # stopped halfway may already have minted a secret or let the application keep a prop.
    spare = {}
    old = previous.get("facts") if isinstance(previous.get("facts"), dict) else {}
    for fid in set(old) | {f["id"] for f in pack["facts"]}:
        new = next((f for f in pack["facts"] if f["id"] == fid), {})
        was = old.get(fid) if isinstance(old.get(fid), dict) else {}
        mint = {n for o in (was, new) for n in (o.get("mint") if isinstance(o.get("mint"), list) else [])}
        keep = {n for o in (was, new) for n in (o.get("keep") if isinstance(o.get("keep"), list) else [])} - mint
        entry = {k: sorted(v) for k, v in (("keep", keep), ("mint", mint)) if v}
        if entry:
            spare[fid] = entry
    admin.call("PUT", manifest, {"type": MANIFEST_TYPE, "props": {
        **{k: previous[k] for k in ("protect", "retired", "checks") if k in previous},  # still in force
        **({"facts": spare} if spare else {}),
        "pack": pack["id"], "version": previous.get("version"), "hash": None, "owns": previous.get("owns", {}),
        "pending": pending}})
    todo = {(s["kind"], s["id"]) for s in steps["steps"] if s["do"] in ("create", "replace")}
    for f in pack["facts"]:
        if ("fact", f["id"]) in todo:
            admin.call("PUT", f"/facts/{_q(f['id'])}", _fact_body(f))
    for s in pack["synapses"]:
        if ("synapse", f"{s['src']}|{s['rel']}|{s['dst']}") in todo:
            admin.call("PUT", f"/facts/{_q(s['src'])}/synapses/{_q(s['rel'])}/{_q(s['dst'])}",
                       {"weight": s["weight"], "props": s["props"]})
    for c in pack["constraints"]:
        if ("constraint", c["id"]) in todo:
            admin.call("PUT", f"/constraints/{_q(c['id'])}", {k: v for k, v in c.items() if k != "id"})
    for s in pack["signals"]:
        if ("signal", s["id"]) in todo:
            admin.call("PUT", f"/signals/{_q(s['id'])}", {k: v for k, v in s.items() if k != "id"})
    for name, cat in pack["catalogues"].items():
        if ("catalogue", name) in todo:
            admin.call("PUT", f"/consult/catalogues/{_q(name)}", dict(copy.deepcopy(cat),
                                                                     version=catalogue_version(pack, name)))
    if ("learn_policy", "learn_policy") in todo:
        admin.call("PUT", "/consult/policy", {"policy": pack["learn_policy"], "owner": f"pack:{pack['id']}"})
    removals = [s for s in steps["steps"] if s["do"] in ("remove", "retire")]
    owners = {}
    if any(s["kind"] == "constraint" for s in removals):
        owners = {c["id"]: c.get("owner") or f"usecase:{pack['id']}"
                  for c in admin.call("GET", "/constraints")["constraints"]}
    for step in removals:
        kind, nid = step["kind"], step["id"]
        if kind == "synapse":
            src, rel, dst = nid.split("|")
            admin.call("DELETE", f"/facts/{_q(src)}/synapses/{_q(rel)}/{_q(dst)}")
        elif kind == "fact" and step["do"] == "retire":
            # Its synapses this pack declared are gone already; the fact stays, as it is, marked retired: a merge,
            # so nothing the application writes meanwhile is reverted or unset.
            read = admin.call("GET", f"/facts/{_q(nid)}", missing_ok=True)
            if read is not None:
                admin.call("PUT", f"/facts/{_q(nid)}", {"type": read["type"], "props": {"retired": True},
                                                        "merge": True})
        elif kind == "fact":
            admin.call("DELETE", f"/facts/{_q(nid)}")
        elif kind == "constraint":
            if nid in owners:
                admin.call("DELETE", f"/constraints/{_q(nid)}?owner={_q(owners[nid])}")
        elif kind == "signal":
            admin.call("DELETE", f"/signals/{_q(nid)}")
        elif kind == "catalogue":
            admin.call("DELETE", f"/consult/catalogues/{_q(nid)}")
        elif kind == "learn_policy":
            admin.call("DELETE", "/consult/policy")
    declared = {f["id"] for f in pack["facts"]}
    retired = [s["id"] for s in removals if s["do"] == "retire"] + sorted(
        nid for nid in previous.get("retired") or [] if nid not in declared
        and admin.call("GET", f"/facts/{_q(nid)}", missing_ok=True) is not None)
    owns = _owns(pack)
    owns["fact"] = owns["fact"] + sorted(set(retired) - set(owns["fact"]))
    final = {"pack": pack["id"], "version": pack["version"], "hash": steps["hash"], "owns": owns}
    if retired:
        final["retired"] = sorted(set(retired))
    options = {f["id"]: {k: f[k] for k in ("keep", "mint") if f.get(k)} for f in pack["facts"]
               if f.get("keep") or f.get("mint")}
    if options:
        final["facts"] = options
    for key in ("protect", "checks"):
        if key in pack:
            final[key] = pack[key]
    admin.call("PUT", manifest, {"type": MANIFEST_TYPE, "props": final})
    return steps


def export(pack_id, admin):
    """The declarations pack ``pack_id`` made, as they are in the brain now: a pack, never what was learned."""
    manifests = _manifests(admin)
    if pack_id not in manifests:
        raise PackError("invalid", f"no pack {pack_id!r} was loaded into this brain")
    m = manifests[pack_id]
    owns = m["owns"]
    out = {"schema": SCHEMA, "id": pack_id, "version": m["version"], "facts": [], "synapses": [], "constraints": [],
           "signals": [], "catalogues": {}}
    retired = set(m.get("retired") or [])
    options = m.get("facts") if isinstance(m.get("facts"), dict) else {}
    for fid in owns.get("fact", []):
        if fid in retired:
            continue  # no longer declared
        f = admin.call("GET", f"/facts/{_q(fid)}", missing_ok=True)
        if f is not None:
            spare = options.get(fid) if isinstance(options.get(fid), dict) else {}
            names = {k: list(spare[k]) for k in ("keep", "mint") if isinstance(spare.get(k), list) and spare[k]}
            hidden = {n for v in names.values() for n in v}  # the application's and the brain's, never exported
            out["facts"].append({"id": f["id"], "type": f["type"],
                                 "props": {k: v for k, v in f["props"].items() if k not in hidden}, **names})
    reads = {}
    for key in owns.get("synapse", []):
        src, rel, dst = key.split("|")
        if src not in reads:
            reads[src] = admin.call("GET", f"/facts/{_q(src)}", missing_ok=True) or {"out": []}
        for e in reads[src]["out"]:
            if (e["rel"], e["dst"]) == (rel, dst):
                out["synapses"].append({"src": src, "rel": rel, "dst": dst, "weight": e["weight"], "props": e["props"]})
    rules = {c["id"]: c for c in admin.call("GET", "/constraints")["constraints"]}
    out["constraints"] = [{k: v for k, v in rules[c].items() if k != "enforced"}  # the brain adds it
                          for c in owns.get("constraint", []) if c in rules]
    signals = {s["id"]: s for s in admin.call("GET", "/signals")["signals"]}
    out["signals"] = [{k: v for k, v in signals[s].items() if v is not None} for s in owns.get("signal", [])
                      if s in signals]
    for name in owns.get("catalogue", []):
        cat = admin.call("GET", f"/consult/catalogues/{_q(name)}", missing_ok=True)
        if cat is not None:
            entry = {"items": cat["items"], "links": cat["links"], "rules": cat["rules"]}
            if cat.get("names"):
                entry["names"] = cat["names"]
            out["catalogues"][name] = entry
    if owns.get("learn_policy"):
        policy = admin.call("GET", "/consult/policy", missing_ok=True)
        if policy is not None:
            out["learn_policy"] = policy["policy"]
    if isinstance(m.get("protect"), dict):
        out["protect"] = m["protect"]
    if isinstance(m.get("checks"), list):
        out["checks"] = m["checks"]
    return out


def apply(pack, graph, adopt=False, allow_rule_changes=False):
    """Load ``pack`` into ``graph``, a brain held in this process, through :class:`LocalAdmin`: the same plan, the
    same refusals (``PackError`` ``refused``, nothing written) and the same validation as :func:`load` over HTTP.
    Returns the plan that was applied."""
    return load(pack, LocalAdmin(graph), adopt=adopt, allow_rule_changes=allow_rule_changes)


def apply_files(graph, paths, name="local", adopt=False, allow_rule_changes=False):
    """Read and :func:`apply` each pack file in ``paths``, in order, to ``graph`` served as ``name``: what a server
    started with ``--pack`` does before it serves. Returns the plans; the first refusal raises ``PackError``."""
    admin = LocalAdmin(graph, name)
    return [load(_read(path), admin, adopt=adopt, allow_rule_changes=allow_rule_changes) for path in paths]


def check(pack):
    """Load ``pack`` into a throwaway in-memory brain: every declaration is validated by the brain itself, bodies
    are held to a server's size limit, nothing outside this process is touched. Returns the plan that was applied."""
    from .graph import Graph
    from .server import MAX_BODY

    return load(validate(pack), LocalAdmin(Graph(), max_body=MAX_BODY))


# ---------------------------------------------------------------------- command line


def _read(path):
    try:
        with open(path, encoding="utf-8-sig") as fh:
            return json.load(fh)
    except (OSError, ValueError) as exc:
        raise PackError("invalid", f"can't read {path}: {exc}") from None


def report(exc, stream=None):
    """Print ``exc`` (a ``PackError``) as the command line's one JSON error line; returns its exit code: 1 for a
    refused plan, 2 otherwise."""
    print(json.dumps({"ok": False, "code": exc.code, "error": str(exc), "details": exc.details}, ensure_ascii=False),
          file=stream or sys.stderr, flush=True)
    return 1 if exc.code == "refused" else 2


def close_brain(graph):
    """Flush and close a brain directory opened with ``neurons.store.open_brain``."""
    with graph.lock:
        graph.flush_activity()
        if graph.log is not None:
            graph.log.close()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m neurons.pack", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="validate a pack in a throwaway brain").add_argument("file")
    for name in ("plan", "load"):
        p = sub.add_parser(name, help=f"{name} a pack against a brain")
        p.add_argument("file")
        p.add_argument("--adopt", action="store_true", help="take over declarations no pack owns")
        p.add_argument("--allow-rule-changes", action="store_true",
                       help="let the pack remove enforced constraints, catalogues or catalogue rules")
    p = sub.add_parser("export", help="write a loaded pack's declarations as JSON")
    p.add_argument("pack")
    for p in sub.choices.values():
        if p.prog.split()[-1] != "check":
            p.add_argument("--url", help="the brain server's origin, e.g. http://localhost:8000 (with --brain)")
            p.add_argument("--brain", help="the brain's name on that server (with --url)")
            p.add_argument("--dir", help="a local brain directory, opened in this process (instead of --url/--brain)")
    args = parser.parse_args(argv)
    if args.command != "check":
        if args.dir is not None and (args.url is not None or args.brain is not None):
            sub.choices[args.command].error("give either --dir or --url with --brain, not both")
        if args.dir is None and (args.url is None or args.brain is None):
            sub.choices[args.command].error("give --url with --brain (a running server) or --dir (a brain directory)")
    graph = None
    try:
        if args.command == "check":
            result = check(_read(args.file))
            print(json.dumps({"ok": True, "pack": result["pack"], "declarations": len(result["steps"]),
                              "warnings": result["warnings"]}, ensure_ascii=False))
            return 0
        if args.dir is not None:
            from .store import BrainLockedError, open_brain

            if args.command != "load" and not os.path.isdir(args.dir):  # plan and export only read
                raise PackError("invalid", f"no brain directory at {args.dir}")

            try:
                graph = open_brain(args.dir)
            except BrainLockedError as error:
                print(error, file=sys.stderr, flush=True)
                return 2
            admin = LocalAdmin(graph)
        else:
            admin = Admin(args.url, args.brain, os.environ.get(ADMIN_ENV, ""))
        if args.command == "export":
            print(json.dumps(export(args.pack, admin), indent=2, ensure_ascii=False))
            return 0
        pack = _read(args.file)
        result = plan(pack, admin, adopt=args.adopt, allow_rule_changes=args.allow_rule_changes)
        if args.command == "load" and not result["refusals"]:
            result = load(pack, admin, adopt=args.adopt, allow_rule_changes=args.allow_rule_changes)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 1 if result["refusals"] else 0
    except PackError as exc:
        return report(exc)
    except Exception as exc:  # a bug, not a refusal: say so distinctly
        print(json.dumps({"ok": False, "code": "unexpected", "error": f"{type(exc).__name__}: {exc}"},
                         ensure_ascii=False), file=sys.stderr)
        return 3
    finally:
        if graph is not None:
            close_brain(graph)


if __name__ == "__main__":
    sys.exit(main())
