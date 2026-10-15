#!/usr/bin/env bash
# Definition of Done: the first usable slice of the episode API (in-process contract + HTTP), transport-independent.
set -uo pipefail
cd "${CLAUDE_PROJECT_DIR:-$(git rev-parse --show-toplevel)}"
BASE=8de3d596eb44c9da05e983a30e78abed4237b621
fail() { echo "DOD FAIL: $*"; exit 1; }

# 1. Every base test still exists; the waiter and protected files unchanged.
for f in $(git ls-tree -r --name-only "$BASE" tests/ | grep '\.py$'); do
  [ -f "$f" ] || fail "base test file removed: $f"
  for t in $(git show "$BASE:$f" | grep -oE '^\s+def (test_[A-Za-z0-9_]+)' | awk '{print $2}'); do
    grep -q "def $t\b" "$f" || fail "base test removed or renamed: $f::$t"
  done
done
changed=$(git diff --name-only "$BASE" -- waiter_brain simulate.py demo.py .claude requirements.txt)
[ -z "$changed" ] || fail "protected files changed: $changed"

# 2. The brain imports only the standard library and itself; no new third-party imports anywhere.
python3 -I - <<'PY' || exit 1
import ast, glob, sys
std = set(sys.stdlib_module_names)
bad = []
for f in glob.glob("neurons/*.py"):
    for n in ast.walk(ast.parse(open(f, encoding="utf-8").read())):
        mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
               [n.module] if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module else []
        bad += [f"{f}: {m}" for m in mods if m.split(".")[0] not in std and m.split(".")[0] != "neurons"]
for f in glob.glob("tests/brain/*.py"):
    for n in ast.walk(ast.parse(open(f, encoding="utf-8").read())):
        mods = [a.name for a in n.names] if isinstance(n, ast.Import) else \
               [n.module] if isinstance(n, ast.ImportFrom) and n.level == 0 and n.module else []
        bad += [f"{f}: {m}" for m in mods if m.split(".")[0] not in std | {"neurons", "brain"}]
if bad:
    print("DOD FAIL: non-standard or waiter imports in the brain or its tests:", bad); sys.exit(1)
PY

# 3. Behaviour probe (AC1-AC4), on a fake restaurant declared as data; no waiter code.
python3 -I - <<'PY' || exit 1
import json, os, shutil, sys, tempfile, threading
sys.path.insert(0, os.getcwd())
problems = []
def check(ok, msg):
    if not ok:
        problems.append(msg)
try:
    from neurons import FACT, LEARNED, Graph, compact, open_brain
    from neurons.episodes import (AlreadySettled, EpisodeBrain, EpisodeClosed, Vetoed, declare_constraint,
                                  declare_signal)
    from neurons.server import handle, make_app
except Exception as exc:
    print(f"DOD FAIL: import: {exc!r}"); sys.exit(1)
DAY = 86400.0
class Clock:
    def __init__(self): self.now = 1_760_000_000.0
    def __call__(self): return self.now
def seed(g):
    for n, t in (("restaurant:main", "restaurant"), ("item:ribeye", "item"), ("item:rioja", "item"),
                 ("item:malbec", "item"), ("item:brownie", "item"), ("item:sorbet", "item"),
                 ("ingredient:walnut", "ingredient"), ("allergen:nuts", "allergen"), ("allergen:sulphites", "allergen")):
        g.add_node(n, t, FACT)
    g.add_edge("item:brownie", "contains", "ingredient:walnut", FACT)
    g.add_edge("ingredient:walnut", "has_allergen", "allergen:nuts", FACT)
    for wine in ("item:rioja", "item:malbec"):
        g.add_edge(wine, "has_allergen", "allergen:sulphites", FACT)
    declare_constraint(g, "constraint:allergens", paths=[["contains", "has_allergen"], ["has_allergen"]],
                       record="declares_allergy")
    declare_signal(g, "signal:accepted", on="accepted", relation="pairs_with", delta=0.5)
    declare_signal(g, "signal:rejected", on="rejected", relation="pairs_with", delta=-0.3)
    declare_signal(g, "signal:ordered", on="committed", relation="popular", delta=0.1, src="restaurant:main")
    return g
def probe(name, fn):
    try:
        fn()
    except Exception as exc:
        problems.append(f"{name} probe crashed: {exc!r}")
DESSERTS = [{"item": "item:brownie", "prior": 1.0}, {"item": "item:sorbet", "prior": 0.5}]
WINES = [{"item": "item:malbec", "prior": 1.0}, {"item": "item:rioja", "prior": 0.8}]

# AC1: constraints are the brain's
def ac1():
    c = Clock(); b = EpisodeBrain(seed(Graph(clock=c)))
    ep = b.open_episode("visit", context={"table": "4", "note": "call me on +34 612 345 678"})
    check(ep == "visit:0001", f"first episode id is {ep!r}, not 'visit:0001'")
    check("612" not in json.dumps(b.episode(ep)["props"]), "context wasn't masked")
    b.record(ep, "declares_allergy", mentions=["allergen:nuts"])
    s = b.suggest(ep, "dessert", DESSERTS)
    check((s["winner"] or {}).get("item") == "item:sorbet", f"nut-allergic table offered {s['winner']}")
    vet = {v["item"]: v.get("reason") for v in s["vetoed"]}
    check("item:brownie" in vet and vet["item:brownie"], f"the brownie isn't listed as vetoed with a reason: {s['vetoed']}")
    try:
        b.commit(ep, "item:brownie"); check(False, "the brownie was committed for a nut-allergic table")
    except Vetoed as v:
        check(bool(v.reason), "Vetoed without a reason")
    check(all(x["item"] != "item:brownie" for x in b.episode(ep)["commitments"]), "a vetoed commit was written")
    b.commit(ep, "item:sorbet")
    sug = b.episode(ep)["suggestions"]
    check(sug and sug[-1]["outcome"] == "accepted", f"committing the suggested item didn't accept it: {sug}")
    again = b.suggest(ep, "dessert", DESSERTS)
    check(all(r["item"] != "item:sorbet" for r in again["ranked"]), "an item already committed was suggested again")
    check(again["winner"] is None and again["suggestion"] is None, "a suggestion was made with no candidate left")
    ep2 = b.open_episode("visit", context={"table": "5"})
    cm = b.commit(ep2, "item:malbec")["commitment"]
    r = b.record(ep2, "declares_allergy", mentions=["allergen:sulphites"])
    check(any(x["commitment"] == cm["id"] and x["item"] == "item:malbec" for x in r["conflicts"]),
          f"a late allergy didn't return the conflicting commitment: {r['conflicts']}")
    b.withdraw(ep2, cm["id"])
    check([x["status"] for x in b.episode(ep2)["commitments"]] == ["withdrawn"], "withdraw didn't mark the commitment")
    k1 = b.commit(ep, "item:rioja", idempotency_key="k-1"); k2 = b.commit(ep, "item:rioja", idempotency_key="k-1")
    check(k2.get("replayed") is True and k1["commitment"]["id"] == k2["commitment"]["id"], "an idempotent commit wasn't replayed")
    check(sum(x["item"] == "item:rioja" for x in b.episode(ep)["commitments"]) == 1, "an idempotent commit wrote twice")
    check([e["id"] for e in b.episodes(status="open", props={"table": "4"})] == [ep], "episodes() didn't filter by props")
probe("AC1", ac1)

# AC2: learning through the contract
def visit(b, c):
    """The guest declines whatever isn't the Rioja, then takes the Rioja when it is suggested."""
    ep = b.open_episode("visit")
    s = b.suggest(ep, "drink", WINES, for_item="item:ribeye")
    while s["winner"] and s["winner"]["item"] != "item:rioja":
        b.record(ep, "declined")
        s = b.suggest(ep, "drink", WINES, for_item="item:ribeye")
    assert s["winner"] and s["winner"]["item"] == "item:rioja", s
    b.commit(ep, "item:rioja")
    out = b.close_episode(ep, "paid")
    c.now += 3600
    return ep, out
def ac2():
    c = Clock(); g = seed(Graph(clock=c)); b = EpisodeBrain(g)
    ep0 = b.open_episode("visit")
    check(b.suggest(ep0, "drink", WINES, for_item="item:ribeye")["winner"]["item"] == "item:malbec",
          "with nothing learned, the higher prior (Malbec) didn't win")
    b.close_episode(ep0, "abandoned")  # its pending suggestion lapses: teaches nothing
    eps = [visit(b, c) for _ in range(3)]
    ep = b.open_episode("visit")
    check(b.suggest(ep, "drink", WINES, for_item="item:ribeye")["winner"]["item"] == "item:rioja",
          "three visits that chose the Rioja didn't make it the next winner")
    check(g.evidence("item:ribeye", "pairs_with", "item:rioja") == {"+": 3, "-": 0},
          f"evidence isn't three episodes: {g.evidence('item:ribeye', 'pairs_with', 'item:rioja')}")
    first_ep, first_out = eps[0]
    w = g.effective_weight("item:ribeye", "pairs_with", "item:rioja")
    again = b.close_episode(first_ep, "paid")
    check(again["learned"] == first_out["learned"] and abs(g.effective_weight("item:ribeye", "pairs_with", "item:rioja") - w) < 1e-9,
          "closing again with the same outcome learned again or answered differently")
    for call in (lambda: b.close_episode(first_ep, "abandoned"), lambda: b.record(first_ep, "said", data={"text": "hi"})):
        try:
            call(); check(False, "a closed episode accepted a write or another outcome")
        except EpisodeClosed:
            pass
    c = Clock(); g = seed(Graph(clock=c)); b = EpisodeBrain(g)
    ep = b.open_episode("visit")
    b.suggest(ep, "drink", WINES, for_item="item:ribeye"); b.record(ep, "declined"); b.commit(ep, "item:malbec")
    b.close_episode(ep, "paid")
    check(g.effective_weight("item:ribeye", "pairs_with", "item:malbec") > 0, "declined-then-committed didn't learn as accepted")
    g2 = Graph(clock=c); b2 = EpisodeBrain(seed(g2)); ep2 = b2.open_episode("visit")
    s2 = b2.suggest(ep2, "drink", WINES, for_item="item:ribeye")
    b2.settle(ep2, s2["suggestion"], "lapsed")
    try:
        b2.settle(ep2, s2["suggestion"], "rejected"); check(False, "a settled suggestion was settled again")
    except AlreadySettled:
        pass
    b2.close_episode(ep2, "paid")
    check(g2.edge("item:ribeye", "pairs_with", s2["winner"]["item"], LEARNED) is None, "a lapsed suggestion taught something")
probe("AC2", ac2)

# AC3: HTTP through handle(), no socket
def call(app, method, path, body=None, token="secret", key=None, raw=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    if key:
        headers["Idempotency-Key"] = key
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else b"")
    status, hdrs, out = handle(app, method, path, headers, data)
    return status, hdrs, (json.loads(out) if out else None)
def ac3():
    c = Clock(); g = seed(Graph(clock=c))
    app = make_app({"main": (g, "secret")}, lock_timeout=0.05)
    check(call(app, "GET", "/v1/health", token=None)[0] == 401, "health answered without a token")
    check(call(app, "GET", "/v1/health", token="wrong")[0] == 401, "a wrong token was accepted")
    st, _, body = call(app, "GET", "/v1/health")
    check(st == 200 and body == {"ok": True}, f"health with the token: {st} {body}")
    noauth = make_app({"main": (seed(Graph(clock=c)), None)})
    check(call(noauth, "GET", "/v1/brains/main")[0] == 403, "a brain without a token didn't answer 403")
    check(call(app, "GET", "/v1/brains/nope")[0] == 404, "an unknown brain didn't answer 404")
    st, _, ep = call(app, "POST", "/v1/brains/main/episodes", {"kind": "visit", "context": {"table": "7"}})
    check(st == 201 and ep and ep.get("id"), f"open over HTTP: {st} {ep}")
    eid = (ep or {}).get("id", "visit:0001")
    base = f"/v1/brains/main/episodes/{eid}"
    check(call(app, "POST", f"{base}/record", {"kind": "declares_allergy", "mentions": ["allergen:nuts"]})[0] == 200, "record over HTTP")
    st, _, err = call(app, "POST", f"{base}/commit", {"item": "item:brownie"})
    check(st == 409 and err and err.get("error") and err.get("code"), f"a vetoed commit over HTTP: {st} {err}")
    st1, _, b1 = call(app, "POST", f"{base}/commit", {"item": "item:sorbet"}, key="idem-1")
    st2, _, b2 = call(app, "POST", f"{base}/commit", {"item": "item:sorbet"}, key="idem-1")
    check(st1 == 200 and st2 == 200 and (b2 or {}).get("replayed") is True, f"Idempotency-Key not replayed: {st2} {b2}")
    st, _, e = call(app, "GET", base)
    check(st == 200 and len(e["commitments"]) == 1, f"GET episode after an idempotent commit: {st} {e}")
    many = [{"item": "item:sorbet", "prior": 0.1}] * 201
    check(call(app, "POST", f"{base}/suggest", {"need": "dessert", "candidates": many})[0] == 413, "201 candidates didn't answer 413")
    check(call(app, "POST", f"{base}/record", raw=b'{"kind": "said", "data": {"text": "' + b"x" * 70000 + b'"}}')[0] == 413,
          "a 70 KB body didn't answer 413")
    check(call(app, "POST", f"{base}/record", {"kind": "said", "mentions": ["item:unicorn"]})[0] == 422, "an unknown mention didn't answer 422")
    st, _, lst = call(app, "GET", "/v1/brains/main/episodes?status=open&props.table=7")
    check(st == 200 and [x["id"] for x in lst["episodes"]] == [eid], f"list with filters: {st} {lst}")
    st, _, s = call(app, "POST", f"{base}/suggest", {"need": "drink", "for": "item:ribeye", "candidates": WINES})
    check(st == 200 and s["winner"] and s["suggestion"], f"suggest over HTTP: {st} {s}")
    st, _, _ = call(app, "POST", f"{base}/suggestions/{s['suggestion']}", {"outcome": "lapsed"})
    check(st == 200, f"settle over HTTP: {st}")
    check(call(app, "POST", f"{base}/suggestions/{s['suggestion']}", {"outcome": "lapsed"})[0] == 409, "settling twice didn't answer 409")
    st, _, out = call(app, "POST", f"{base}/close", {"outcome": "paid"})
    check(st == 200 and "learned" in out, f"close over HTTP: {st} {out}")
    check(call(app, "POST", f"{base}/close", {"outcome": "abandoned"})[0] == 409, "closing with another outcome didn't answer 409")
    held = threading.Event(); release = threading.Event()
    def hold():
        with g.lock:
            held.set(); release.wait(2)
    t = threading.Thread(target=hold); t.start(); held.wait(2)
    try:
        st, hdrs, _ = call(app, "GET", base)
        check(st == 503 and any(k.lower() == "retry-after" for k in hdrs), f"a busy lock answered {st} {hdrs}")
    finally:
        release.set(); t.join()
probe("AC3", ac3)

# AC4: restarts and the snapshot format
def ac4():
    d = tempfile.mkdtemp(prefix="dod-"); c = Clock()
    try:
        g = seed(open_brain(d, clock=c, durable=False)); b = EpisodeBrain(g)
        ep = b.open_episode("visit", context={"table": "2"})
        first = b.commit(ep, "item:ribeye", idempotency_key="restart-1")
        g.log.close()
        g = open_brain(d, clock=c, durable=False); b = EpisodeBrain(g)
        again = b.commit(ep, "item:ribeye", idempotency_key="restart-1")
        check(again.get("replayed") is True and again["commitment"]["id"] == first["commitment"]["id"],
              "an idempotency key didn't survive a restart")
        check(b.episode(ep)["status"] == "open", "the episode didn't survive a restart")
        other = b.open_episode("visit")
        check(other != ep, "an episode id was reused after a restart")
        b.close_episode(ep, "paid")
        compact(g, d); g.log.close()
        snap = json.load(open(os.path.join(d, "snapshot.json"), encoding="utf-8"))
        check(snap.get("format") == 1, f"the snapshot's format is {snap.get('format')!r}, not 1")
        g = open_brain(d, clock=c, durable=False)
        check(EpisodeBrain(g).episode(ep)["status"] == "closed", "a closed episode didn't survive compaction")
        g.log.close()
        snap["format"] = 99
        with open(os.path.join(d, "snapshot.json"), "w", encoding="utf-8") as f:
            json.dump(snap, f)
        try:
            open_brain(d, clock=c, durable=False).log.close(); check(False, "a snapshot of unknown format was loaded")
        except Exception:
            pass
    finally:
        shutil.rmtree(d, ignore_errors=True)
probe("AC4", ac4)

if problems:
    print("DOD FAIL:\n  " + "\n  ".join(problems)); sys.exit(1)
PY

# 4. Suite green and grown; the waiter's scripts still run; documentation and the ADR.
out=$(python3 -m unittest discover -s tests -t tests 2>&1 | tail -3)
echo "$out" | grep -q "^OK" || fail "tests are not green: $out"
n=$(echo "$out" | grep -oE "Ran [0-9]+" | grep -oE "[0-9]+")
[ "${n:-0}" -gt 307 ] || fail "the suite didn't grow: ${n:-0} tests (base 307)"
python3 simulate.py >/dev/null 2>&1 || fail "simulate.py fails"
python3 demo.py >/dev/null 2>&1 || fail "demo.py fails"
[ -f docs/EPISODE_API.md ] && grep -q "/v1/brains/" docs/EPISODE_API.md || fail "docs/EPISODE_API.md doesn't document the routes"
grep -q "^- Status: accepted" docs/adr/0001-episode-api-contract.md || fail "ADR-0001 isn't accepted"
grep -qi "deployment amendment" docs/adr/0001-episode-api-contract.md || fail "ADR-0001 has no deployment amendment"
grep -q "EPISODE_API.md" README.md || fail "README.md doesn't link docs/EPISODE_API.md"

echo "DOD PASS"
