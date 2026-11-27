# neurons

A persistent knowledge-graph brain for goal-driven assistants. A use case declares its **facts**, its **constraints**
and its **learning signals** as data. It then works through **episodes**: it opens one, records what happens, asks for
suggestions the constraints have already filtered, commits to actions the brain can veto, and closes with an outcome
the brain learns from once. Everything is written to an append-only log before it is applied, so the brain wakes up
after a restart knowing what it learned.

- Standard library only, no runtime dependencies, Python 3.10 or later.
- Version 0.3.0. The changes are in [CHANGELOG.md](CHANGELOG.md).
- Private package: the repository is private and the package has no license yet. Use it only with the owner's
  permission.

## Install

The current working tree also contains an additive knowledge-reuse pilot: `KnowledgeBrain(graph)` exposes `observe`, `publish`, `revoke`, `resolve` and `feedback`. It keeps candidate evidence separate from approved, scoped, fresh knowledge and returns `answer`, `refresh`, `clarify` or `reason` without calling a model. HTTP/MCP and TypeScript expose the same lifecycle with separate publication authority. See [the contract and readiness report](../docs/KNOWLEDGE_REUSE.md). This unreleased pilot is not implied to be present in the pinned tag below; live economics and production readiness are not established.

Pin a tag, so a later change on the default branch never reaches you by surprise:

```
pip install "neurons @ git+https://github.com/farithjhg/persisting-ai-neurons@v0.3.0"
```

In a `requirements.txt` file:

```
neurons @ git+https://github.com/farithjhg/persisting-ai-neurons@v0.3.0
```

The repository is private, so pip needs credentials for GitHub. Use either of these:

- **SSH**, with a key your GitHub account accepts:

  ```
  pip install "neurons @ git+ssh://git@github.com/farithjhg/persisting-ai-neurons.git@v0.3.0"
  ```

- **HTTPS with a token**: a fine-grained personal access token with read access to this repository's contents. (The
  `GITHUB_TOKEN` that GitHub Actions provides can't read another private repository.) Keep it in a CI secret, for
  example `NEURONS_TOKEN`, and hand it to git for the one command only (git 2.31 or later), so it is never written to
  `~/.gitconfig`:

  ```
  GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0="url.https://x-access-token:${NEURONS_TOKEN}@github.com/.insteadOf" \
      GIT_CONFIG_VALUE_0="https://github.com/" \
      pip install "neurons @ git+https://github.com/farithjhg/persisting-ai-neurons@v0.3.0"
  ```

  In a Docker build, pass the token as a BuildKit secret (`RUN --mount=type=secret,id=neurons_token ...`) rather than
  as a build argument or an `ENV`. Never commit a token in `requirements.txt` or a Dockerfile: a token in a URL or a
  layer ends up in logs and images.

From a local checkout: `pip install /path/to/persisting-ai-neurons`.

## Quick start

A café that must never offer a dairy drink to a guest who declared a dairy allergy, and that learns which drink goes
with the carrot cake. These blocks run as written, in order:

```python
from neurons import FACT, EpisodeBrain, Graph, Vetoed, declare_constraint, declare_signal

g = Graph()  # in memory; open_brain(directory) gives one that persists (below)
for id, type in [("cafe:main", "cafe"), ("cake:carrot", "cake"), ("drink:flat_white", "drink"),
                 ("drink:espresso", "drink"), ("drink:oat_latte", "drink"),
                 ("ingredient:milk", "ingredient"), ("allergen:dairy", "allergen")]:
    g.add_node(id, type, FACT)
g.add_edge("drink:flat_white", "contains", "ingredient:milk", FACT)
g.add_edge("ingredient:milk", "has_allergen", "allergen:dairy", FACT)

# A drink is off the table when it contains something with an allergen a guest declared.
declare_constraint(g, "constraint:allergens", paths=[["contains", "has_allergen"]], record="declares_allergy")
# What an outcome teaches: an accepted pairing strengthens it, a declined one weakens it.
declare_signal(g, "signal:pairs", on="accepted", relation="pairs_with", delta=0.5)
declare_signal(g, "signal:declined", on="rejected", relation="pairs_with", delta=-0.3)
declare_signal(g, "signal:ordered", on="committed", relation="popular", delta=0.1, src="cafe:main")

brain = EpisodeBrain(g)
DRINKS = [{"item": "drink:flat_white", "prior": 1.0}, {"item": "drink:espresso", "prior": 0.7},
          {"item": "drink:oat_latte", "prior": 0.6}]

ep = brain.open_episode("visit", context={"table": "4"})
brain.record(ep, "declares_allergy", data={"text": "no dairy, please"}, mentions=["allergen:dairy"])

s = brain.suggest(ep, "drink", DRINKS, for_item="cake:carrot")
print("vetoed:", s["vetoed"][0]["item"], "-", s["vetoed"][0]["reason"])
print("suggested:", s["winner"]["item"])                  # the espresso: the flat white is off the table
try:
    brain.commit(ep, "drink:flat_white")
except Vetoed as v:
    print("commit refused:", v.reason)

brain.record(ep, "declined")                               # the guest doesn't want the espresso
s = brain.suggest(ep, "drink", DRINKS, for_item="cake:carrot")
brain.commit(ep, s["winner"]["item"])                      # the oat latte, which accepts the suggestion
print(brain.close_episode(ep, "paid")["learned"])          # what this visit taught, applied once
```

The next guest has no allergy, and what the first visit taught now outweighs the flat white's higher prior:

```python
ep = brain.open_episode("visit", context={"table": "7"})
s = brain.suggest(ep, "drink", DRINKS, for_item="cake:carrot")
print("next time:", s["winner"]["item"], [(r["item"], r["score"]) for r in s["ranked"]])
assert s["winner"]["item"] == "drink:oat_latte"
```

A brain on disk survives restarts, and so do its episodes, their idempotency keys and what they taught:

```python
import tempfile
from neurons import compact, open_brain

directory = tempfile.mkdtemp()
disk = open_brain(directory)
disk.add_node("drink:tea", "drink", FACT)
brain = EpisodeBrain(disk)
ep = brain.open_episode("visit")
first = brain.commit(ep, "drink:tea", idempotency_key="order-1")
disk.log.close()                                           # close a brain before another process opens it

disk = open_brain(directory)                               # a restart
brain = EpisodeBrain(disk)
again = brain.commit(ep, "drink:tea", idempotency_key="order-1")
assert again["replayed"] and again["commitment"] == first["commitment"]
brain.close_episode(ep, "paid")
compact(disk, directory)                                   # snapshot.json now says "format": 1
disk.log.close()
```

## Automatic trust (unreleased)

`TrustBrain(graph)` builds trusted, condition-scoped answers from use and machine evidence alone, with no human on
the automatic path (policy `trust/1`, design in [BRAIN_AS_A_SERVICE.md](../docs/BRAIN_AS_A_SERVICE.md), sections 6
and 7):

```python
from neurons import TrustBrain, open_brain

trust = TrustBrain(open_brain("./brain"))
trust.declare_key("shipping.days", fields=["country"], risk="low", patterns=["how long does delivery take"],
                  template="Delivery to {country} takes {answer} days.")
trust.ground_document("faq", revision="1", text="| shipping.days | country=ES | 2 |")
claim = trust.capture("shipping.days", conditions={"country": "ES"}, answer=2, origin="model",
                      subject="customer-1", event_id="c-1")["id"]
trust.evidence(claim, kind="E1", event_id="g-1", subject="extractor", document="faq",
               quote="| shipping.days | country=ES | 2 |", conditions={"country": "ES"}, answer=2)
# ... three verified customers accept it (E4 with weight=1.0; the default weight is 0.25); seven days later:
trust.answer(subject="customer-9", question="How long does delivery take?", context={"country": "ES"})
# {"decision": "trusted", "text": "Delivery to ES takes 2 days.", ...}
```

- `answer` returns exactly one of `trusted`, `provisional` (run your own verify step, E0, before serving), `clarify`,
  `miss` (call the model, then `capture`), `unknown` or `refused` (a constraint the key declares forbids the answer
  for the episode; the result carries the violations and no answer).
- Hard constraints: `declare_key(..., constraints=[...], item="answer")` (or `item` = one of the key's fields) and
  `answer(..., episode=...)`. A declared constraint that reads episode records needs the episode (`clarify` with
  `missing == ["episode"]` otherwise). Only the key's own enforced constraints are evaluated.
- Evidence kinds: E0 same-model verification, E1 grounding in a document, E2 a source-of-record read, E3
  cross-family verification (independent only for a configured verifier pair), E4 customer outcomes, E5 an optional
  admin review. E0 and E4 alone never make a claim trusted.
- Every write takes an event id and is idempotent. States are recomputed from the stored evidence and the clock, so a
  restart gives the same answers.
- Personal data is refused with `TrustError` code `personal_data`. Answers, quotes and source values are checked for
  email, phone and card numbers. Subjects, event ids and condition values are checked for email addresses only.
- Over HTTP: `POST /v1/brains/{brain}/trust/(capture|evidence|answer|claim)`, `GET /v1/brains/{brain}/trust/stats`,
  and the admin routes `POST /v1/brains/{brain}/admin/trust/(keys|documents|evidence)`. MCP has the same tools and the
  TypeScript client the same methods.
- Evidence boundaries over HTTP and MCP. The brain token submits E0 and E4 only, with a weight of at most 0.25 per
  subject (not a total). Grounding and verification (E1, E3) need the verifier token from `NEURONS_VERIFIER_TOKEN` on
  `POST /v1/brains/{brain}/trust/verifier/evidence`; source reads (E2) need the connector token from
  `NEURONS_CONNECTOR_TOKEN` on `POST /v1/brains/{brain}/trust/connector/evidence`. A weight above 0.25 needs a signed
  report: headers `X-Neurons-Timestamp` (Unix seconds), `X-Neurons-Request-Id` (1 to 128 printable ASCII characters,
  used once) and `X-Neurons-Signature: v1=<hex>`, where hex is the lowercase hex HMAC-SHA256 with `NEURONS_REPORT_KEY`
  (at least 32 bytes) over `METHOD\nPATH\nTIMESTAMP\nREQUEST_ID\n` and the body. Errors: 401 `bad_signature`, 401
  `stale_signature` (more than 300 seconds from the server's clock), 409 `replayed_request`, 400 for partial or
  malformed headers (a request with none of them is simply unsigned), 403 when no report key is set. A route whose
  token is not set answers 403 to everyone. A replay inside the window right after a restart is accepted, and changes
  nothing because trust writes are idempotent by event id. A request id is used up once its signature verifies, even
  if the request then fails, so a retry needs a new id. MCP agent tools have the brain token's role; E1, E2, E3 and
  weights above 0.25 go through the admin tool there (listed only with `--enable-admin`). In-process `TrustBrain`
  calls are not restricted.

What is not built yet, including subject erasure, operations and key rotation, is listed in the design's
implementation status. Product readiness is not established.

## Consult and domain packs (unreleased)

The core holds no business knowledge. A domain arrives as a **pack**, a JSON file that the admin API loads into a
running brain:

```bash
python -m neurons.pack check my-domain.json
python -m neurons.pack load my-domain.json --url http://localhost:8000 --brain demo   # NEURONS_ADMIN_TOKEN
```

A pack holds facts, synapses, constraints, signals, consult catalogues and the consult learn policy. Loading the same
pack again writes nothing, and `plan` shows the difference without writing. Changing or removing a rule needs
`--allow-rule-changes`, and one pack can't take over what another owns. Examples are in `examples/packs`.

The host asks the brain before its own model with `POST /v1/brains/<b>/consult/recall`:
- **HIT:** a learned answer comes back, with no model call.
- **MISS:** the host answers with its own model and teaches the brain with `.../consult/learn`.

What may be learned is the pack's learn policy:
- topics never learned;
- kinds of thing an answer may never name, and patterns it may never match;
- a catalogue whose items a learned answer may name only when they're allowed for the session.

Hard rules are catalogue rules: `declare` (add-only) and `check` (`allowed`, `vetoed`, `unknown`; missing data is
never allowed).

Every learned answer keeps evidence. The host reports outcomes with `.../consult/outcome`, and wrong answers are
withdrawn. With `audit_floor` in the policy, a HIT asks the host to audit it now and then. With `max_wrong_upper`,
every HIT must be audited while the audited wrong rate's 95% upper bound is above it. `GET .../consult/metrics` reports
the rate and its bound. The brain never calls a model.

## Concepts

- **Neurons and synapses** in three layers. `FACT` is curated by the use case and never learned. `EPISODIC` is what
  happened in one episode. `LEARNED` is experience across episodes: it is reinforced, it decays (half-life 30 days),
  and it becomes long-term when enough distinct episodes teach it.
- **A constraint** (`declare_constraint`) is a FACT neuron. A candidate or a commitment is vetoed when a path from the
  item, along any of the constraint's relation sequences, ends at a neuron that a record of the declared kind in the
  same episode mentions. Only FACT synapses are followed: a learned weight can never add, decide or lift a veto.
  Since 0.3.0 a constraint can be declared in the `constraint/v1` form (`docs/CONSTRAINT_CONTRACT.md`): all seven
  shapes are enforced by the engine and every fully-specified constraint carries `enforced: true`.
- **A signal** (`declare_signal`) is a FACT neuron that says what an outcome teaches. An `accepted` or `rejected`
  signal reinforces `suggestion.for -relation-> suggestion.item`. A `committed` signal reinforces
  `src -relation-> item` for every commitment that was not withdrawn.
- **An episode** is one EPISODIC neuron holding its context, records, suggestions, commitments and idempotency keys.
  Every operation is one logged write to it.

## API

Everything below is importable from `neurons`.

| Call | Returns | Notes |
|---|---|---|
| `declare_constraint(graph, id, paths=None, record=None, *, shape=None, **fields)` | the neuron id | Without `shape`, 0.2.0's call: `paths` is a list of relation lists, e.g. `[["contains", "has_allergen"]]`, and `record` the kind whose mentions end a forbidden path. With `shape`, the `constraint/v1` form (below). `id` is the neuron id; `constraint:` is prefixed when missing. Declaring again replaces the whole rule. |
| `constraints(graph)` | list | Every declared constraint, in id order, with its id and stored fields. A rule in the `constraint/v1` form carries `enforced`; a rule declared as 0.2.0 declared it is listed as 0.2.0 listed it, without the key, and is enforced: read `c.get("enforced", True)`. |
| `signals(graph, on=None)` | list | The declared signals, in id order (`id`, `on`, `relation`, `delta`, `src`); only those for outcome `on` when given. |
| `declare_signal(graph, id, on, relation, delta, src=None)` | the neuron id | `on` is `accepted`, `rejected` or `committed`. `delta` is a finite non-zero number. A `committed` signal needs an existing `src`; an `accepted`/`rejected` one takes none (it learns from the suggestion's `for`). `signal:` is prefixed when missing. |
| `EpisodeBrain(graph)` | | The episode API over a brain. |
| `open_episode(kind, context=None, subject=None)` | `"<kind>:<nnnn>"` | Ids are never reused, even after restarts or archiving episodes, as long as the `episodes:counter` neuron that holds the numbers is never archived or deleted. String values in `context` are masked (card numbers, phone numbers, email addresses); keys are kept as given. A string `context["task"]` must name an existing FACT neuron; otherwise the open is refused (`ValueError`), writes nothing and uses up no id. |
| `record(ep, kind, data=None, mentions=(), idempotency_key=None)` | `{"record", "conflicts"}` | String values in `data` are masked. When a constraint reads `kind`, every open commitment is re-checked, and each conflict is returned as `{"commitment", "item", "reason"}`; every mention must also be an existing neuron, and when path rules read `kind` (`path_hits_record`, or `path` with `record`), its type must be one that some such rule's paths end at (the FACT destinations of FACT synapses with a path's last relation); otherwise the record is refused (`ValueError`) and writes nothing. With no such synapse yet, any type is accepted. `kind="declined"` settles the pending suggestion as rejected. |
| `suggest(ep, need, candidates, for_item=None)` | `{"suggestion", "winner", "ranked", "vetoed"}` | `candidates` is `[{"item", "prior"}]`. Drops items already committed or rejected in the episode. Lists the vetoed ones as `{"item", "reason"}`. Ranks the rest by prior + learned (ties keep the candidates' order). The winner becomes the pending suggestion and the previous one lapses. With no candidate left, `winner` and `suggestion` are `None`. |
| `commit(ep, item, qty=1, idempotency_key=None)` | `{"commitment"}` | Raises `Vetoed` (with `.reason`) and writes nothing. Accepts the pending suggestion when it names the same item. |
| `withdraw(ep, commitment_id)` | `None` | The commitment's status becomes `withdrawn`. |
| `settle(ep, suggestion_id, outcome, idempotency_key=None)` | `{"suggestion", "outcome"}` | `outcome` is `accepted`, `rejected` or `lapsed`. Settling an already settled suggestion raises `AlreadySettled`. |
| `close_episode(ep, outcome, idempotency_key=None)` | `{"episode", "learned"}` | Learns once (below). Closing again with the same outcome returns the same result; another outcome raises `EpisodeClosed`. |
| `episode(ep)` | dict | `id`, `kind`, `status`, `outcome`, `opened_at`, `closed_at`, `subject`, `props` (the masked context), `pending_suggestion`, `suggestions`, `commitments`, `records`. A copy: changing it changes nothing. |
| `episodes(status=None, kind=None, props=None)` | list | At most 200 episodes in memory, oldest first. `props` matches context values. |

**Constraints in the `constraint/v1` form** (`docs/CONSTRAINT_CONTRACT.md`). `declare_constraint` takes
`shape`, one of `path`, `membership`, `compare`, `count`, `required`, `scope` or 0.2.0's `path_hits_record`, which is
`path` with `expect="absent"`. A `path` rule takes `expect` (`absent`, `present` or `all_in`) and `paths`; an
`absent` rule also takes the `record` kind or `against` (a reference or a list of them, such as
`against="guard:human-only"`), `record` deciding when both are given. One with neither, or with no `record` and an
empty or malformed `against`, is refused. `engine` (a string), `owner` (`usecase:<name>` or `tenant:<id>`) and
`on_fail` (one of `handover`, `refuse`, `refuse_with_alternative`, `cancel`, `confirm`, `drop`, `flag`, or a map from
the moments `suggest`, `act`, `recheck` to one of them) are validated and stored; a malformed one raises `ValueError`
and writes nothing. Any other field of a shape (`against`, `values`, `allowed`, `left`, `op`, `right`, `set`, `min`,
`max`, `ref`, `a`, `b`, `keys`, ...) is stored as given, in its JSON form, as long as JSON can hold it; a field that
is None counts as absent; `enforced`, `type`, `layer`, `self` and the empty name are refused. This engine evaluates
all seven constraint shapes: `path_hits_record`, `path` (with `absent`, `present`, or `all_in`), `membership`,
`compare`, `count`, `required`, and `scope`. Every fully-specified constraint carries `enforced: true`. These blocks
run after the ones above:

```python
from neurons import constraints, signals

declare_constraint(g, "constraint:allergens", paths=[["contains", "has_allergen"]], record="declares_allergy",
                   shape="path", expect="absent", engine="constraint/v1", owner="usecase:cafe",
                   on_fail={"suggest": "drop", "act": "refuse_with_alternative", "recheck": "cancel"})
declare_constraint(g, "constraint:categories", shape="count", set="episode.commitments",
                   owner="tenant:r1", on_fail="drop")
print([(c["id"], c.get("enforced", True)) for c in constraints(g)])   # allergens True, categories True
print([x["id"] for x in signals(g)])
```

**Learned score.** For each candidate, learned is the sum of the effective LEARNED weights into it, for each distinct
(source, relation) pair of the declared signals. The source is `for_item` for `accepted`/`rejected` signals and `src`
for `committed` ones.

**What a close teaches.**
- Each declared signal teaches each synapse at most once per episode, passing the episode id, so a synapse counts the
  distinct episodes that taught it.
- A suggestion that was rejected but whose item was committed anyway (and not withdrawn) counts as accepted.
- Lapsed suggestions teach nothing, and a suggestion still pending at the close lapses.
- When one episode settles the same (for, item) pair both ways, its last settled suggestion decides.
- A neuron deleted before the close teaches nothing, so `learned` is exactly what was applied.

**Idempotency.**
- A repeated `idempotency_key` returns the first result with `"replayed": True` and writes nothing.
- Keys are stored with the episode, so they survive restarts.
- A key belongs to one operation: reusing it for another raises `ValueError`.
- Once an episode is closed, every write raises `EpisodeClosed`, including a retried `record`, `commit` or `settle`
  key. Only `close_episode` replays after the close.

**Errors.**
- Bad input raises `ValueError` and writes nothing.
- An unknown episode, commitment or suggestion raises `KeyError`.
- `Vetoed`, `EpisodeClosed` and `AlreadySettled` are the contract's own errors.

**Persistence.**
- `open_brain(directory)` loads `snapshot.json`, then replays `events.jsonl`. `compact(graph)` (the directory defaults
  to the one the brain was opened from) writes a fresh snapshot and empties the log, and returns `{"seq",
  "events_removed", "snapshot_bytes"}`. It is the only way a deleted fact or a forgotten answer leaves the disk, and
  nothing runs it on its own: call it, run `python -m neurons.maintain compact --brain DIR` on a brain no process holds,
  or, while it is served, `POST /v1/brains/<name>/admin/compact` (admin token) or the MCP admin tool `brain_compact`.
  The snapshot's rename is synced before the log is emptied, so a power loss in between can't lose both.
- A brain directory the brain creates is owner-only (`0700`), and its files are `0600`; opening a brain also takes
  group and other access off the files it already has (POSIX).
- A failed append (a full disk, a failed fsync) cuts the log back to where its line began before the error is raised,
  so the next write starts on a fresh line and the write that failed is neither applied nor on disk. If that cut fails
  too, the log raises `LogBrokenError` on every later write until the brain is reopened.
- The snapshot carries `"format": 1`. A snapshot without one is read as format 1, and any other value is refused with
  `ValueError` rather than misread.
- A line of `events.jsonl` is committed only when it ends with a newline, and a write returns only after its whole line
  is written (and fsync'd with `durable=True`, the default). Bytes after the last newline are a torn tail, left by a
  crash in the middle of a write: never applied. Opening the brain copies them byte for byte to a new
  `events.jsonl.torn.<n>` next to the log, for forensics, and cuts the log back to its last committed line, so every
  acknowledged write survives a process crash and the next one starts on a fresh line (surviving power or OS loss
  needs `durable=True`, and Windows cannot fsync the directory entry of a new file). `compact` does not remove the
  `.torn.<n>` files: they may hold the bytes of a write that was never applied, so delete them yourself once read
  (erasing a person's data must cover them too).
- A committed line that is not valid JSON is corruption, not a crash. `open_brain` raises `CorruptLogError` (a
  `json.JSONDecodeError` whose message names the log and `line N`) and changes nothing in the directory.
  `repair(directory)` (`python -m neurons.maintain repair --brain DIR`) finds the first committed line that can't be read
  or applied on top of the snapshot and reports it; with `apply=True` (`--apply`) it moves that line and everything
  after it, byte for byte, to a new `events.jsonl.corrupt.<n>` and cuts the log back, so the brain opens with every
  event before the damage. It takes the lock, so stop the brain's server first. Like `.torn.<n>`, the `.corrupt.<n>`
  files are yours to read and delete.
- `open_brain(directory, read_only=True)` reads a brain another process holds: no lock, no repair, no file changed.
  The directory must exist, a torn tail is skipped, and every write raises `ReadOnlyError` before anything changes. A
  compaction between reading the snapshot and the log is detected and read again. `inspect(graph)` (`python -m
  neurons.maintain inspect --brain DIR`, read-only) reports the sequence number, counts per layer, the events in the log,
  and every LEARNED synapse with its stored weight, the weight it ranks with now and its evidence.
- Integrity: every log line carries `crc` (CRC-32 of the rest of the line) and the snapshot `checksum` (SHA-256 of
  the rest), so a changed byte inside valid JSON is refused (`CorruptLogError`, `CorruptSnapshotError`), not loaded.
  Lines and snapshots from before checksums load as before. `verify(directory)` (`python -m neurons.maintain verify`)
  checks every checksum and replays the brain without the lock.
- `set_props` logs only what changed when that is smaller (a `patch` event: list items appended or replaced, dict keys
  merged or dropped), so an episode that grows one commitment at a time logs one commitment per write: 200 commits
  take 82 KB instead of 2.6 MB. A log with `patch` events needs this version or later to be read.
- `export_brain(graph, path, knowledge_only=False)` (`python -m neurons.maintain export --brain DIR --out F`) writes
  the brain as one gzip file, `neurons.export/1`, sealed with SHA-256 (`--knowledge-only` leaves episodes out);
  `import_brain(path, directory)` (`import --brain NEW --from F`) restores it into an empty directory and proves it
  loads. The repository's brain exports to about 3.5 KB.
- `hygiene.report(graph)` (`python -m neurons.maintain hygiene --brain DIR`, read-only; `inspect --hygiene` adds it)
  checks whether what the brain holds is still sound, where `verify` checks its files: learning starved (too few
  settled suggestions taught anything), a FACT ranking flipped by learning taught by fewer than 5 episodes, a lesson
  contested both ways, a learned weight decayed to noise, an episode open for over 7 days, an orphan neuron. Each
  finding names its subject and evidence; nothing is changed.
- On macOS `os.fsync` stops at the drive's cache, so durable writes there use `F_FULLFSYNC`, which reaches the disk
  (falling back to `fsync` on a file system without it). It is slower: a few hundred synced writes a second.
- One process owns a brain directory at a time. `open_brain` takes an exclusive, non-blocking lock on the sidecar file
  `brain.lock` before it reads anything and holds it until `graph.log.close()` (idempotent; `graph.log` is part of the
  public API for that). A second open, in another process or in the same one, raises `BrainLockedError` (a
  `RuntimeError` naming the directory) and touches nothing; it does not wait. A refused open releases the lock, and the
  operating system drops it when the holding process dies, so a killed holder never leaves a stale lock.
  `python -m neurons.server` and `python -m neurons.mcp` on a held brain print one line naming the directory (after
  any warning about an unset token) and exit with status 2. On Linux and macOS the server checks a fixed `--port`
  first, so a port that is already taken is reported as before (an `OSError` traceback), even when the brain is held
  too. On Windows, Python's `SO_REUSEADDR` hides a taken port from that check, so a held brain shows the lock line.

**Known limits.**
- A close is at most once: it writes the outcome and its plan, then applies the reinforcements. A crash between the
  two loses that episode's learning rather than ever learning it twice.
- Each write logs the episode's lists in full, so a long episode grows the log quadratically until the next `compact`.

## HTTP server

The same episode API over HTTP, for clients in other processes and languages. The server is a thin wrapper over the
library: it authenticates, validates, maps errors to status codes and logs, and adds no behaviour of its own. It comes
with the package (standard library only) and serves one brain per process:

```
NEURONS_BRAIN_TOKEN="$(openssl rand -hex 32)" NEURONS_ADMIN_TOKEN="$(openssl rand -hex 32)" \
    python -m neurons.server --brain ./brain --name cafe --port 8000
```

- It prints one line, `{"listening": "http://127.0.0.1:8000"}`, then serves until SIGTERM or Ctrl-C. On SIGTERM it
  finishes the requests in flight, flushes and closes the brain, and exits 0.
- It binds `127.0.0.1` by default and speaks plain HTTP: anything beyond one machine puts a TLS terminator in front.
- `--name` is the brain's name in the URL (default: the directory's base name). `--port 0` picks a free port.
- `--lock-timeout` (default 2 s): how long a request waits for the brain before the server answers 503.
- `--request-timeout` (default 5 s): how long a connection may stay silent. A body that stops arriving gets 408, and
  an idle connection is closed. SIGTERM waits at most this long for an idle client, so keep it under your
  supervisor's grace period (Docker's is 10 s).
- **Seeding over HTTP.** The admin API (below) declares facts, synapses, constraints and signals and reads facts, so
  a client needs no Python to set a brain up or to build its candidates and priors. Seeding with the library before
  the server starts (`open_brain`, `declare_constraint`, `declare_signal`, then `graph.log.close()`) still works.

For TypeScript and Node.js there is a client: [`clients/typescript`](../clients/typescript/README.md) in the repository.

### Local launchers

From a repository checkout, use [`run-brain.ps1`](../run-brain.ps1) (PowerShell) or
[`run-brain.sh`](../run-brain.sh) (Bash). Both have an editable configuration section at the top and load the
repository's local `.env` through `python-dotenv` (included in `requirements.txt`). Set distinct, random
`NEURONS_BRAIN_TOKEN` and `NEURONS_ADMIN_TOKEN` values there or in the environment; existing environment values win.
The launchers require both tokens and never print them. Keep `.env` out of version control.

**Named callers.** Instead of one brain token shared by every client, give each caller its own:
`NEURONS_CALLERS_FILE=callers.json`, holding `{"callers": {"<name>": {"role": "brain" | "connector" | "verifier",
"sha256": "<hash>"}}}`, where the hash comes from `python -m neurons.maintain token-hash` (the token on stdin; the file
never holds a token). Every request's log line names its caller (`"caller": "caller:<name>"`, or the shared token's
role); deleting an entry revokes that caller alone, since the file is read again when it changes, and a bad edit keeps
the callers last read. A caller's token can't be one of the shared tokens. The admin role stays one token.

```powershell
./run-brain.ps1
./run-brain.ps1 -BrainName support -Port 8001
```

```bash
bash ./run-brain.sh
BRAIN_NAME=support PORT=8001 bash ./run-brain.sh
```

Run one command for each server you need. Each name defaults to its own `brain/<name>` directory; assign a different
port to each concurrent server, and never point two processes at the same directory. A new directory starts empty,
with no domain-specific knowledge; seed it through the admin API. Restarting reopens the stored brain.

Paths are relative to the repository, regardless of the shell's working directory. PowerShell defaults to
`.venv/Scripts/python.exe` (`-PythonExecutable` overrides it). Bash checks `.venv/bin/python`, then the Windows venv,
then `python3` (`PYTHON_EXECUTABLE` overrides it). The default listener is `http://127.0.0.1:8000`; these launchers do
not provide HTTPS or public hosting. Stop a foreground server with Ctrl-C.

### HTTP learning demo

[`demo-brain-server.py`](../demo-brain-server.py) demonstrates the generic server using technical support, not
the waiter. It seeds facts, expert priors, outcome signals and an incompatibility rule entirely through HTTP.
Five sessions with explicitly scripted feedback change the preferred solution from restarting an application to
rebuilding its cache. A final offline session vetoes the learned favorite: experience cannot override the rule.

Start a dedicated demo server in one terminal (choose PowerShell or Bash):

```powershell
./run-brain.ps1 -BrainName demo-support -Port 8001
```

```bash
BRAIN_NAME=demo-support PORT=8001 bash ./run-brain.sh
```

With the repository's virtual environment activated, run the demo in another terminal:

```sh
python demo-brain-server.py
```

The variables at the top configure the URL, Brain name, iterations, timeout and scenario data. Command-line
overrides include `--url`, `--brain`, `--iterations` (at least 3), `--timeout` and `--verbose`. For example:

```sh
python demo-brain-server.py --url http://127.0.0.1:8002 --brain demo-support-2 --iterations 5 --verbose
```

Credentials come from the environment or the repository's `.env`, with the environment taking precedence.
Each request prints its method, route, status and elapsed time; rankings show `prior`, `learned` and `score`;
closing a training episode prints its reinforcement deltas. `--verbose` additionally prints the synthetic JSON
request and response bodies, never authorization headers. The script verifies the changed winner, unchanged
curated priors, and refusal of the forbidden commitment, exiting nonzero on a failed check.

The Brain must be empty and reserved for the demo: do not run concurrent writers. The script refuses existing
facts or episode history before seeding, never deletes knowledge, and never automatically retries writes. Failed
or completed runs leave their data on the server for inspection. To repeat from scratch, launch another Brain
with a new name and directory (and a different port if the first is still running); set matching demo arguments.

This is deterministic Brain observability, not LLM tracing: the demo makes no model calls and sends no data to a
tracing service. Its feedback is synthetic, and demonstrates graph-weight learning rather than model training.

**Web reference client.** The [Brain Console](../apps/console/README.md) selects existing Brain Servers, previews
and imports JSON knowledge, runs deterministic Brain-only chat, and shows evidence and learning results. It also
publishes the [Brain OpenAPI contract](../apps/console/public/contracts/brain.openapi.json), a seed JSON Schema,
an interaction-profile schema, and a separate chat-adapter API contract. Start it from the repository root with
`npm --prefix apps/console install` then `npm --prefix apps/console start`. It adds no dependencies to `neurons`.

**Authentication.** Every route, the health route included, needs `Authorization: Bearer <token>`. The token comes
from the `NEURONS_BRAIN_TOKEN` environment variable only (never the command line, where other users could read it),
must be printable ASCII, is compared in constant time and is never logged. Without it, every route answers 403. A
request http.server can't parse, or a method it doesn't know (`BREW`), is answered before the token is read (400,
404 or 413, the same for every path, so it reveals nothing about the routes). The admin routes under
`/v1/brains/{brain}/admin` take the admin token from `NEURONS_ADMIN_TOKEN` instead, under the same rules, and only
it: the brain token opens no admin route, the admin token no other (401 either way), the two must differ, and without
an admin token every admin route answers 403 while the rest serves.

**Routes.** All under `/v1`. Request and response bodies are JSON objects; the responses are the library's return
values (above). A body field that is `null` counts as absent when the field is optional; an unknown field is refused
with 400, so nothing is silently dropped.

| Route | Body | Answer |
|---|---|---|
| `GET /v1/health` | | `200 {"ok": true}` (liveness; takes no lock) |
| `GET /v1/brains/{brain}` | | `200 {"brain", "version", "stats", "open_episodes"}` (readiness) |
| `POST /v1/brains/{brain}/episodes` | `{"kind", "context"?, "subject"?}` | `201` the episode |
| `GET /v1/brains/{brain}/episodes?status=&kind=&props.<key>=` | | `200 {"episodes": [...]}`, at most 200, oldest first |
| `GET /v1/brains/{brain}/episodes/{id}` | | `200` the episode |
| `POST .../episodes/{id}/record` | `{"kind", "data"?, "mentions"?}` | `200 {"record", "conflicts"}` |
| `POST .../episodes/{id}/suggest` | `{"need", "candidates", "for"?}` | `200 {"suggestion", "winner", "ranked", "vetoed"}` |
| `POST .../episodes/{id}/commit` | `{"item", "qty"?}` | `200 {"commitment"}` |
| `POST .../episodes/{id}/commitments/{cid}/withdraw` | `{}` or none | `200` the episode |
| `POST .../episodes/{id}/suggestions/{sid}` | `{"outcome"}` | `200 {"suggestion", "outcome"}` (settle) |
| `POST .../episodes/{id}/close` | `{"outcome"}` | `200 {"episode", "learned"}` |
| `POST /v1/brains/{brain}/query` | `{"start"?, "traverse"?, "select"?, "limit"?}` | `200 {"items": [...]}` (graph query) |

Only the methods in the table are routes: HEAD and OPTIONS answer 404 like any other unknown route (HEAD does not
mirror GET). Ids contain `:`, which may be sent as is or as `%3A`. `qty` is an integer from 1 to 2^53 - 1, so a JavaScript client
holds it exactly. `context`, `props` filters and `data` follow the library's rules (masked strings; filters match
string values).

**Idempotency.** `record`, `commit`, `settle` and `close` take an `Idempotency-Key` header (1 to 128 printable ASCII
characters). A repeated key returns the first result with `"replayed": true` and writes nothing, even after a restart
and even if a neuron it mentioned has been deleted since. A key belongs to one operation of one episode. Once an
episode is closed, only `close` replays: a retried `record`, `commit` or `settle` gets 409 `episode_closed`. The other
writes refuse the header with 400 (`open` is not idempotent by key; `suggest` and `withdraw` are safe to repeat), and
reads ignore it. Retry a write only with its key.

**Admin API.** All under `/v1/brains/{brain}/admin` (`...` below), with the admin token. Declaring is `PUT` by id and
replaces what was there: `201` when it was created, `200` when it was replaced. Deleting is idempotent:
`200 {"deleted": <id>, "existed": true|false}`. No admin route takes an `Idempotency-Key` (400 if sent): every admin
call is safe to repeat as it is. Reads and writes take the brain's lock with the same 503 budget as the episode
routes, and each request logs one line whose `op` is `admin.<resource>.<verb>` (`admin.facts.declare`, ...).

| Route | Body | Answer |
|---|---|---|
| `GET .../admin/facts?type=&limit=` | | `200 {"facts": [...], "total"}`: FACT-layer neurons (constraints and signals are FACT neurons too), id order, at most `limit` (default 200, at most 1000) |
| `GET .../admin/facts/{id}` | | `200 {"id", "type", "layer", "props", "out": [{"rel", "dst", "weight", "props"}], "in": [{"src", "rel", "weight", "props"}]}`, FACT synapses only; 404 unless `id` is a FACT neuron |
| `PUT .../admin/facts/{id}` | `{"type", "props"?}` | `201`/`200 {"id", "type", "layer": "fact", "props"}`; the props replace the old ones |
| `DELETE .../admin/facts/{id}?cascade=true` | | `200 {"deleted", "existed"}`; 409 `referenced` while synapses remain and `cascade` isn't set, 409 `protected` when the library refuses |
| `PUT .../admin/facts/{src}/synapses/{rel}/{dst}` | `{"weight"?, "props"?}` | `201`/`200 {"src", "rel", "dst", "layer": "fact", "weight", "props"}`; weight (default 1) and props replace the old ones |
| `DELETE .../admin/facts/{src}/synapses/{rel}/{dst}` | | `200 {"deleted", "existed"}` |
| `GET .../admin/constraints` | | `200 {"constraints": [...]}`, id order, each with `enforced` |
| `GET .../admin/constraints/{id}` | | `200` the constraint |
| `PUT .../admin/constraints/{id}` | `{"shape", "owner", "engine"?, "on_fail"?, ...the shape's fields}` | `201`/`200` the constraint, with `enforced` |
| `DELETE .../admin/constraints/{id}?owner=` | | `200 {"deleted", "existed"}`; `owner` (required) says who deletes |
| `GET .../admin/signals` | | `200 {"signals": [...]}`, id order |
| `PUT .../admin/signals/{id}` | `{"on", "relation", "delta", "src"?}` | `201`/`200 {"id", "on", "relation", "delta", "src"}` |
| `DELETE .../admin/signals/{id}` | | `200 {"deleted", "existed"}` |
| `POST .../admin/compact` | empty | `200 {"seq", "events_removed", "snapshot_bytes"}`: snapshot written, log emptied |

- Ids and relations declared over HTTP are 1 to 200 printable characters without whitespace; `constraint:` and
  `signal:` are prefixed when missing, and `:` may be sent as `%3A`. A fact's `type` follows the same rule. A prop
  can't be named `id`, `type`, `layer` or `self` (a synapse's: `src`, `rel`, `dst`, `layer`, `weight`, `self`), nor
  be empty: those are the graph's own parameters.
- Constraint and signal neurons are the rule routes': the facts routes read and list them but refuse to declare or
  delete them (409 `conflict`), and a synapse never touches a rule neuron (422). An id held by a neuron of another
  type or layer is a 409 `conflict` on every declare and delete.
- A synapse declared again with a prop dropped is deleted and re-added, which resets its `count` and `updated_at`;
  the library reads neither on a FACT synapse.
- A constraint comes back as the library lists it plus `enforced` (true for a rule declared with 0.2.0's library,
  which lists without the key there). The form, the kinds and what is enforced are the library's (above): unknown
  fields of a shape pass through; an unknown shape, `expect`, `owner`, `on_fail` value or a reserved name (the
  library's, plus `id` and `graph` over HTTP) is a 400.
- Ownership: a constraint owned by `usecase:<name>`, or declared with the library without an owner, is not changed or
  deleted by a `tenant:<id>` actor: the `PUT` body's `owner` and the `DELETE`'s `?owner=` say who acts, and the answer
  is 403 `not_owner` with nothing written. That is the only ownership rule: a use case may change anything, and one
  tenant may change another's rule, since a brain serves one tenant with one admin token. The brain enforces the rule
  on the owner the caller declares; with one admin token per brain, the product's backend is what keeps a tenant from
  claiming to be the use case.

**Errors.** Always `{"error": "<message>", "code": "<code>"}`. Codes never change meaning; new ones may be added.

| Status | `code` | When |
|---|---|---|
| 400 | `bad_request` | A request line that can't be read, not a JSON object, nested over 32 levels, a number too large to store in `context` or `data`, a missing, mistyped or unknown field, a bad filter, a bad `Content-Length` or a chunked body, an `Idempotency-Key` that is malformed or sent to a route that takes none |
| 401 | `unauthorized` | Missing or wrong token |
| 403 | `forbidden` | The server has no token (`NEURONS_BRAIN_TOKEN` unset), or no admin token (`NEURONS_ADMIN_TOKEN` unset) on an admin route |
| 403 | `not_owner` | A `tenant:` actor changing or deleting a use case's constraint |
| 404 | `not_found` | Unknown route, method, brain, episode, commitment, suggestion, fact or constraint |
| 408 | `timeout` | The body didn't arrive within `--request-timeout` |
| 409 | `vetoed` | A constraint forbids the commit; the body adds `"item"` and `"reason"` |
| 409 | `episode_closed` | A write to a closed episode, or a close with another outcome |
| 409 | `already_settled` | Settling a suggestion that already has an outcome |
| 409 | `idempotency_conflict` | The key already answered another operation of the episode |
| 409 | `conflict` | A fact, constraint or signal declared or deleted under an id that another kind of neuron holds, or a rule neuron through the facts routes |
| 409 | `referenced` | Deleting a fact that still has synapses, without `cascade=true` |
| 409 | `protected` | The library refuses the delete (`ProtectedError`: episode history depends on it, or an allergen still linked to food) |
| 413 | `too_large` | A body over 64 KB, more than 200 candidates, or a request line or header too long |
| 422 | `unknown_neuron` | A candidate, `for`, mention or committed item that is not a neuron of the brain; a synapse end that is not a fact; a `committed` signal's `src` that is not a neuron |
| 422 | `bad_prior` | A prior that is not a finite number |
| 500 | `internal` | A bug: the traceback goes to the `neurons.errors` logger, which may carry request data in an exception's message: keep its output as private as the brain directory |
| 503 | `busy` | The brain stayed busy past `--lock-timeout`; nothing was written. `Retry-After: 1` |

Vetoed candidates (`vetoed`), conflicts and error bodies are always JSON objects, so later releases can add fields to
them without breaking clients.

**Logs.** One JSON line per request on the `neurons.server` logger: `brain`, `episode`, `op`, `status`, `ms` and
`replayed`. Never a body, data, prop value, rule content or token. The CLI writes them to stderr.

**Limits worth knowing.** A body is read before the answer, so the client never sees a reset: up to 1 MB for a body
over the 64 KB limit, and only up to 64 KB from a caller without the token. The request timeout applies to each read:
a client that keeps sending a byte at a time holds its connection (and delays a SIGTERM) for longer, and there is no
cap on connections or rate limit, so keep the server on localhost or behind a proxy that has them. One process serves
one brain, and one process may write a brain directory at a time.

The server can also run inside a Python program, which is how the tests drive it:

```python
import json
import threading
import urllib.request

from neurons import FACT, Graph
from neurons.server import make_server

g = Graph()
g.add_node("drink:tea", "drink", FACT)                     # seeded in Python, as always
server = make_server(g, "a-long-random-token", "cafe", port=0)
threading.Thread(target=server.serve_forever, daemon=True).start()
host, port = server.server_address[:2]
request = urllib.request.Request(f"http://{host}:{port}/v1/brains/cafe/episodes", method="POST",
                                 data=json.dumps({"kind": "visit"}).encode(),
                                 headers={"Authorization": "Bearer a-long-random-token",
                                          "Content-Type": "application/json"})
with urllib.request.urlopen(request) as answer:
    print("over HTTP:", answer.status, json.load(answer)["id"])
server.shutdown()                                          # stop serving, then
server.server_close()                                      # wait for the requests in flight
```

## Stability policy

The package follows [Semantic Versioning](https://semver.org/).

- **Public API:** the names exported from `neurons` (`neurons.__all__`), with the signatures, return shapes and errors
  documented above (`constraints` and `signals` since 0.3.0). Everything else is internal and may change in any
  release. That includes `neurons.episodes` helpers such as `violations`, `Graph` methods and attributes that start
  with `_`, and the event log's line format.
- **HTTP API:** the `/v1` routes, the admin routes included, their bodies and the error codes above, the
  `python -m neurons.server` options, `NEURONS_BRAIN_TOKEN` and `NEURONS_ADMIN_TOKEN`, and
  `neurons.server.make_server`. Within `/v1` changes are additive only: new routes, new optional fields, new error
  codes. A field is never removed or retyped and a code never changes meaning; a breaking change opens `/v2`.
  Everything else in `neurons.server` is internal.
- **On-disk format:** the snapshot's `format` number. A release that changes what a brain directory holds either reads
  the old format or bumps the number and refuses the old one with a clear error. It never silently misreads it. The
  current format is 1.
- **Before 1.0:** a minor release (0.x.0) may break the public API or the on-disk format, and a patch release (0.x.y)
  never does. Every break is listed in [CHANGELOG.md](CHANGELOG.md) with what to change. From 1.0, breaking changes
  need a major release.
- **Tags:** every release is a git tag `vX.Y.Z`. Pin one; the default branch is not a release.
