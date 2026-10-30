# Implementation Plan — Priority Fixes 2026-10-28

Worktree: `/Volumes/SSD_FARITH/actual-developments/dev-testing/agentic-ai-projects/persisting-ai-neurons/.worktrees/priority-fixes`

Verification command for every step:
```
python -m pytest tests/ -x -q
```
run from the worktree root.

---

## Ordering dependencies

- Fix 1 and Fix 5 both touch `neurons/server.py`; do Fix 1 first, then Fix 5 amends the same file.
- Fix 2 and Fix 3 are fully independent of each other and of Fix 1/5; they touch different files.
- Fix 4 (docs) is independent of all code fixes but should come last — final test-count numbers are confirmed after the code changes land.
- Recommended order: 1 → 2 → 3 → 5 → 4.

---

## Fix 1 — Propagate `on_fail` through the constraint engine

### What to do

`on_fail` is already validated and stored in constraint props (lines 119–120 of `neurons/episodes.py`). Nothing emits it to callers. Make three call sites pass it through, and update the HTTP 409 mapping in `server.py`.

**Step 1a — `violations()` return value (episodes.py)**

`violations()` returns `[{"constraint": ..., "reason": ...}]`. Add the constraint's stored `on_fail` value to each
dict:

```python
{"constraint": c["id"], "reason": reason, "on_fail": c.get("on_fail", "refuse")}
```

The default is `"refuse"` (when a constraint was declared without `on_fail`).

**Step 1b — `suggest()` veto entries (episodes.py)**

In `EpisodeBrain.suggest()`, the vetoed list is built as:

```python
vetoed.append({"item": item, "reason": self._vetoes(found)})
```

`_vetoes()` only joins reasons. Change the veto entry to include `on_fail`:

```python
on_fail_action = self._on_fail_for(found)   # new helper, see below
vetoed.append({"item": item, "reason": self._vetoes(found), "on_fail": on_fail_action})
```

Add a `_on_fail_for(found)` helper on `EpisodeBrain` that picks the first constraint's `on_fail` for the `suggest`
moment, or `"refuse"` if none is set. `found` is a list of violation dicts (now carrying `on_fail`). The method
resolves the moment-map form: if `on_fail` is a dict, look up `on_fail.get("suggest", "refuse")`; if it is a
string, return it; fall back to `"refuse"`. Use the first violation's value — the instruction says do not change
evaluation logic, so just propagate whatever the first firing constraint declared.

**Step 1c — `Vetoed` exception (episodes.py)**

Add an `on_fail` field to the `Vetoed` exception:

```python
class Vetoed(Exception):
    def __init__(self, item, reason, on_fail="refuse"):
        super().__init__(reason)
        self.item = item
        self.reason = reason
        self.on_fail = on_fail
```

In `EpisodeBrain.commit()`, when raising `Vetoed`, pass `on_fail` from the violations:

```python
if found:
    on_fail_action = self._on_fail_for(found, moment="act")
    raise Vetoed(item, self._vetoes(found), on_fail=on_fail_action)
```

For the `"act"` moment: if `on_fail` is a dict, use `on_fail.get("act", "refuse")`; if a string, use it; default `"refuse"`.

**Step 1d — `record()` conflict entries (episodes.py)**

In `EpisodeBrain.record()`, conflicts are appended as:

```python
conflicts.append({"commitment": c["id"], "item": c["item"], "reason": self._vetoes(found)})
```

Extend to include `on_fail` for the `"recheck"` moment:

```python
conflicts.append({
    "commitment": c["id"], "item": c["item"],
    "reason": self._vetoes(found),
    "on_fail": self._on_fail_for(found, moment="recheck"),
})
```

**Step 1e — HTTP 409 mapping (server.py)**

In `Api._library()`, the `Vetoed` handler currently is:

```python
except Vetoed as exc:
    raise ApiError(409, "vetoed", f"{exc.item} is vetoed", item=exc.item, reason=exc.reason) from None
```

Add `on_fail` to the extra kwargs so the response body includes it:

```python
except Vetoed as exc:
    raise ApiError(409, "vetoed", f"{exc.item} is vetoed",
                   item=exc.item, reason=exc.reason, on_fail=exc.on_fail) from None
```

The `ApiError.extra` dict is already unpacked into the JSON body.

### Files to modify

- `neurons/episodes.py`: `violations()`, `Vetoed.__init__`, `EpisodeBrain.suggest()`, `EpisodeBrain.commit()`, `EpisodeBrain.record()`, new `_on_fail_for()` helper
- `neurons/server.py`: `Api._library()` Vetoed handler

### Tests to add

Add to `tests/brain/test_episodes.py` (a new `OnFailPropagationTest` class):

- `test_suggest_veto_carries_on_fail_string`: declare a constraint with `on_fail="drop"`, run `suggest` against a violating candidate, assert `vetoed[0]["on_fail"] == "drop"`.
- `test_suggest_veto_carries_on_fail_for_suggest_moment`: declare with `on_fail={"suggest": "handover", "act": "refuse"}`, run suggest, assert `vetoed[0]["on_fail"] == "handover"`.
- `test_commit_vetoed_carries_on_fail`: declare with `on_fail="refuse_with_alternative"`, run `commit`, catch `Vetoed`, assert `.on_fail == "refuse_with_alternative"`.
- `test_commit_vetoed_uses_act_moment`: declare with `on_fail={"suggest": "drop", "act": "cancel"}`, catch `Vetoed`, assert `.on_fail == "cancel"`.
- `test_record_conflict_carries_on_fail`: declare a `path_hits_record` constraint with `on_fail="flag"`, commit an item, record the violating kind, assert `conflicts[0]["on_fail"] == "flag"`.
- `test_on_fail_defaults_to_refuse_when_absent`: constraint declared without `on_fail`, verify suggest veto has `"on_fail": "refuse"`, commit raises `Vetoed` with `.on_fail == "refuse"`.
- Tests for each of the 7 `on_fail` values passing through (`handover`, `refuse`, `refuse_with_alternative`, `cancel`, `confirm`, `drop`, `flag`): one parameterised loop, checking `suggest` and `commit` paths.

Add to `tests/server/test_routes.py` (or `test_errors.py`):

- `test_commit_409_includes_on_fail`: seed a constraint with `on_fail="refuse_with_alternative"`, `POST /commit` an allergen item, assert response body has `"on_fail": "refuse_with_alternative"`.

### Verify

```
python -m pytest tests/brain/test_episodes.py tests/server/test_routes.py tests/server/test_errors.py -x -q
```

---

## Fix 2 — Remove allergen hardcoding from `neurons/graph.py`

### What to do

**Step 2a — `Graph` constructor (graph.py)**

Add two parameters to `Graph.__init__`:

```python
def __init__(self, log=None, clock=time.time, half_life_days=30.0,
             protected_types=frozenset(), protected_relations=frozenset()):
    ...
    self.protected_types = frozenset(protected_types)
    self.protected_relations = frozenset(protected_relations)
```

**Step 2b — `delete_node()` (graph.py)**

Current code (lines ~145–148):

```python
if node.layer == FACT and any(e.layer == EPISODIC for e in incident):
    raise ProtectedError(f"{id} is referenced by visit history; retire it instead of deleting")
if node.type == "allergen" and any(e.rel == "has_allergen" for e in incident):
    raise ProtectedError(f"{id} is still linked to food; remove those has_allergen links first")
```

Replace with:

```python
if node.layer == FACT and any(e.layer == EPISODIC for e in incident):
    raise ProtectedError(f"{id} is referenced by episodic memory; retire it instead of deleting")
if (self.protected_types and node.type in self.protected_types
        and self.protected_relations
        and any(e.rel in self.protected_relations for e in incident)):
    raise ProtectedError(
        f"{id} (type {node.type!r}) is still linked by a protected relation; remove those links first"
    )
```

The second guard is now generic. It only fires when both sets are non-empty and the node matches.

**Step 2c — waiter_brain `Graph` instantiation**

`waiter_brain/` does not instantiate `Graph` directly — it uses `open_brain()` from `neurons.store`, which creates a `Graph` internally via its own import. The `Waiter` class receives a graph already open. The protected-type guard must therefore be injected after `open_brain` returns.

Look at `waiter_brain/waiter.py`: the `Waiter.__init__` receives a `Graph` and stores it as `self.g`. Add a one-liner there:

```python
class Waiter:
    def __init__(self, g):
        self.g = g
        self.g.protected_types = frozenset({"allergen"})
        self.g.protected_relations = frozenset({"has_allergen"})
        ...
```

This preserves identical runtime behaviour: after constructing a `Waiter`, the allergen guard is active. `Graph.__init__` keeps its defaults as empty frozensets so test code that constructs `Graph()` directly is unaffected.

### Files to modify

- `neurons/graph.py`: `Graph.__init__`, `Graph.delete_node`
- `waiter_brain/waiter.py`: `Waiter.__init__`

### Tests to add / update

In `tests/brain/test_graph.py`:

- `test_protected_types_and_relations_block_delete`: create a `Graph(protected_types=frozenset({"allergen"}), protected_relations=frozenset({"has_allergen"}))`, add allergen node + has_allergen edge, call `delete_node` with `cascade=True`, assert `ProtectedError` with generic message (not containing "food" or "visit history").
- `test_protected_types_empty_does_not_block`: same node/edge but `Graph()` (no protection), confirm `delete_node` raises `ReferencedError` not `ProtectedError` (still referenced, just not protected).
- `test_protected_types_only_fires_when_both_sets_match`: node is type `"allergen"` but edge rel is `"ingredient_of"` (not in protected_relations) → no `ProtectedError`.
- Update `test_a_fact_referenced_by_an_episode_can_only_be_retired`: the error message now says "episodic memory" not "visit history". Update the assertion if it checks the message string.

In `tests/test_crud.py` (waiter integration):

- `test_allergen_linked_to_food_cannot_be_deleted`: this test already passes — verify it still passes after the refactor (the protection comes from `Waiter.__init__` setting the frozensets). No source change needed in the test, but confirm the test name and logic remain correct.

### Verify

```
python -m pytest tests/brain/test_graph.py tests/test_crud.py -x -q
```

---

## Fix 3 — Total unverified weight cap in trust core

### What to do

**Step 3a — add the constant (trust.py)**

After the existing `ACCEPTS_NEEDED = 3.0` line, add:

```python
MAX_TOTAL_UNSIGNED_WEIGHT = 3.0   # total E4 weight across all subjects; equal to the promotion threshold
```

**Step 3b — clamp `_accepts()` (trust.py)**

Current `_accepts()` (lines ~241–249) sums per-subject max weights without a total cap:

```python
return sum(weights.values())
```

Replace the return with:

```python
return min(sum(weights.values()), MAX_TOTAL_UNSIGNED_WEIGHT)
```

That is the only change to `_accepts()`. The per-subject cap (each subject contributes at most its maximum weight record, which callers bound at ≤ 1.0 via `_weight()`) stays in place; the total is then additionally clamped.

### Files to modify

- `neurons/trust.py`: add `MAX_TOTAL_UNSIGNED_WEIGHT = 3.0` constant, change `return` in `_accepts()`

### Tests to add

Add to `tests/brain/test_trust.py` (new `TotalUnsignedCapTest` class):

- `test_many_subjects_capped_at_max_total_unsigned`: declare a low-risk key with no independent evidence. Add E4 accepts from 13 distinct subjects each with weight 0.25 (total naively 3.25, capped to 3.0) — but without any independent item (E1/E2/E3/E5), the claim must remain `"observed"` or `"provisional"` at best, not `"trusted"` (this tests that E0+E4 alone never trust, which is pre-existing behaviour, but also confirms the cap doesn't inflate past 3.0).
- `test_claim_with_few_real_subjects_still_promotes`: add E1 grounding (independent item) plus 3 distinct matured E4 accepts at weight 1.0 each — claim must reach `"trusted"`.  The total (3.0 from 3 subjects) is exactly at the cap; it must still pass.
- `test_total_cap_is_per_claim`: two separate claims, each with 7 subjects contributing weight 0.25. Each is capped independently at 3.0; they do not share a pool.
- `test_total_unsigned_weight_constant_value`: assert `neurons.trust.MAX_TOTAL_UNSIGNED_WEIGHT == 3.0`.

### Verify

```
python -m pytest tests/brain/test_trust.py -x -q
```

---

## Fix 5 — Make `/v1/health` token-optional

### What to do

The `_respond` method in `Handler` (inside `make_handler`) chooses the credential for every route:

```python
credential = "admin" if ADMIN_PATH.fullmatch(url.path) else next(
    (name for name, path in CREDENTIAL_PATHS.items() if path.fullmatch(url.path)), "brain")
self._authorize(credential)
```

`/v1/health` matches none of the admin or credential paths, so it gets `"brain"` and requires the brain token.

The fix: after routing succeeds and `op == "health"`, skip `_authorize`. The cleanest approach is to set `denied = None` directly when the routed op is `"health"`:

```python
try:
    if op == "health":
        denied = None   # health is unauthenticated: liveness probes need no token
    else:
        credential = "admin" if ADMIN_PATH.fullmatch(url.path) else next(
            (name for name, path in CREDENTIAL_PATHS.items() if path.fullmatch(url.path)), "brain")
        self._authorize(credential)
        denied = None
except ApiError as exc:
    denied = exc
```

But `op` is only available after `api.route()` succeeds. `unrouted` holds the exception when it fails. The structure already handles this correctly: when routing fails, `op` is not set. Use the existing `unrouted` check to guard:

```python
try:
    if unrouted is None and op == "health":
        denied = None
    else:
        credential = "admin" if ADMIN_PATH.fullmatch(url.path) else next(
            (name for name, path in CREDENTIAL_PATHS.items() if path.fullmatch(url.path)), "brain")
        self._authorize(credential)
        denied = None
except ApiError as exc:
    denied = exc
```

This keeps auth unchanged for all other routes. An unknown path (`unrouted is not None`) still goes through the normal credential path so the token verdict comes before the 404.

Also update the module docstring first line to remove "the health route included" from the auth description.

### Files to modify

- `neurons/server.py`: `_respond()` in `make_handler` (the credential selection block), module docstring

### Tests to add / update

In `tests/server/test_auth.py`:

- `test_health_returns_200_without_token`: call `GET /v1/health` with `token=None` (no Authorization header), assert `(200, {"ok": True})`. This confirms the exemption works.
- Update `test_every_route_is_forbidden_health_included` (class `NoTokenConfiguredTest`): remove `/v1/health` from the `ROUTES` list tested in that case (when the brain token is not configured, health still works even without a token; the 403 behaviour comes from the token being `None` in the server, not from the route itself). Alternatively keep the test as-is and add a new test for the configured-token server. Read the test carefully before editing; the `NoTokenConfiguredTest` class tests a server started with `token=None` — health should return 200 even there. Adjust accordingly.
- `test_health_ignores_wrong_token`: call `GET /v1/health` with a wrong/garbage token — assert still returns 200 (the token is ignored).

### Verify

```
python -m pytest tests/server/test_auth.py -x -q
```

---

## Fix 4 — Documentation drift

Read each file in full before editing. Do not change any line not listed here.

### 4a. `README.md`

Three stale numbers:
- Line 27: `540 tests` → `762 tests`
- Line 28: `179 brain-only tests` → `349 brain-only tests`
- Line 339: `390 tests` → `762 tests`
- Line 665: `540 tests; tests/brain/ are the 179 brain-only ones` → `762 tests; tests/brain/ are the 349 brain-only ones`

Verify the count first: run `python -m pytest tests/ --co -q 2>/dev/null | tail -1` from the worktree — currently outputs `762 tests collected`.

### 4b. `docs/CONSTRAINT_CONTRACT.md`

The status line at the top of the file reads:

> Status: **the form is built, the engine is proposed**. `neurons` 0.3.0 declares, stores and lists constraints in
> this form … with `enforced` saying what the engine evaluates: `path` with `expect: absent` (v0.1.0's `path_hits_record`), and nothing else yet.

Replace with:

> Status: **the form is built and fully enforced**. `neurons` 0.3.0 declares, stores, lists and evaluates all seven constraint shapes (`path`, `path_hits_record`, `membership`, `compare`, `count`, `required`, `scope`), in Python and over the admin API, with `enforced: true` for every shape. The outcomes, `as_of`, structured verdicts and the learning write policy remain proposals.

### 4c. `neurons/CHANGELOG.md`

In the 0.3.0 entry, find the line:

> `path_hits_record` and `path`/`absent` are evaluated as before; the other kinds are stored and listed with `enforced: False` and take part in no veto until a later release evaluates them.

Replace with:

> All seven shapes (`path_hits_record`, `path`, `membership`, `compare`, `count`, `required`, `scope`) are evaluated by the constraint engine. `path_hits_record` and `path`/`absent` behave as in 0.2.0; the five additional shapes are now fully enforced.

### 4d. `neurons/README.md`

Find the paragraph (around line 232):

> This engine evaluates `path_hits_record` and `path`/`absent` exactly as 0.2.0 evaluates `path_hits_record`; every other kind is stored and listed with `enforced: False` and takes part in no veto or re-check until a later release evaluates it.

Replace with:

> This engine evaluates all seven constraint shapes: `path_hits_record`, `path` (with `absent`, `present`, `all_in`), `membership`, `compare`, `count`, `required`, and `scope`. Every declared constraint that is fully specified carries `enforced: true`.

Also find the example print line (line ~245):

```python
print([(c["id"], c.get("enforced", True)) for c in constraints(g)])   # allergens True, categories False
```

Update the comment to:

```python
print([(c["id"], c.get("enforced", True)) for c in constraints(g)])   # allergens True, categories True
```

Add `POST /v1/brains/{brain}/query` to the routes table in `neurons/README.md`. Find the routes table and add a row after the `GET /v1/brains/{brain}/episodes/{id}` row (or wherever the episode operation rows end and before admin rows begin):

```
| `POST` | `/v1/brains/{brain}/query` | Execute a graph query; see `query_graph` |
```

### 4e. `docs/DESIGN_AUDIT.md`

The summary table currently has:

```
| PARTIAL | 7 | R10, R15, R18, R23, R24, R27, R28 |
...
| MISSING | 1 | R26 |
```

And the note above says R24 and R26 are now implemented.

Update those two rows: move R24 from PARTIAL to IMPLEMENTED, move R26 from MISSING to IMPLEMENTED, and adjust the counts:

```
| IMPLEMENTED | Built as proposed, with evidence in the code (and usually a test) |   (count: 21)  R01–R09, R12–R14, R16, R17, R19–R22, R24, R26, R29
| PARTIAL     | ...                                                                  |   (count: 5)   R10, R15, R18, R23, R27, R28
| MISSING     | Not built                                                            |   (count: 0)
```

Read the exact current text of the rows before editing.

### Files to modify

- `README.md`
- `docs/CONSTRAINT_CONTRACT.md`
- `neurons/CHANGELOG.md`
- `neurons/README.md`
- `docs/DESIGN_AUDIT.md`

### Tests for Fix 4

No automated tests for doc-only changes. Manual review: search for the old strings and confirm they are gone.

### Verify

```
python -m pytest tests/ -x -q
```

(Full suite must still pass — docs changes must not break import-time checks or packaging tests that scan source strings.)

---

## Full-suite verification

After all fixes are applied:

```
python -m pytest tests/ -x -q
```

Expected: all 762+ tests pass (the new tests add to the count).
