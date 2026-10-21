# Brain Server in Postman

## Import and connect

1. In a recent Postman desktop app, import [BrainServer.postman_collection.json](BrainServer.postman_collection.json)
   and [Local.postman_environment.json](Local.postman_environment.json).
2. Select **Brain Server - Local** as the active environment.
3. Set the local values of `brain_token` and `admin_token` from `NEURONS_BRAIN_TOKEN` and `NEURONS_ADMIN_TOKEN` in your
   repository's `.env`. Both template values are intentionally blank. Postman does not load `.env` automatically.
4. Keep `base_url=http://127.0.0.1:8001` and `brain_name=demo-support` to inspect the existing Python demo's Brain.
   The server must still be running. Start it again with the same name and directory to reopen it, never while
   another process is already using that directory.
5. Send **API Explorer / Health**, then **Brain info**, **Admin / List facts** and **Episodes / List episodes**.

Keep credentials local; do not share their values or export a populated environment into this repository. The
secret type masks the input but is not a guarantee that an export or shared environment excludes the values.
Keep admin credentials restricted to trusted operators. These are testing artifacts, not a public client login.

## API Explorer

The Explorer contains all 24 current routes, grouped into health, episodes and administration. Send individual
requests in the order appropriate to your test; this folder is a reference, not an ordered write scenario.

| Variable | Purpose |
|---|---|
| `base_url`, `brain_name` | Server origin and Brain name; do not include `/v1` in the origin |
| `brain_token`, `admin_token` | Separate bearer tokens; admin requests select the admin token automatically |
| `episode_id`, `suggestion_id`, `commitment_id` | Automatically captured after creation; set a collection value to inspect an existing resource |
| `fact_id`, `fact_type`, `item_id`, `relation` | Resources used by the fact, synapse and episode request bodies |
| `constraint_id`, `signal_id`, `owner` | Rule resources and the declared actor; ownership is not a separate authentication identity |
| `candidates` | JSON array of candidate IDs and prior scores; the default matches the support demo |
| `episode_kind`, `need`, `outcome`, `settlement` | Episode inputs; settlement is `accepted`, `rejected`, or `lapsed` |
| `idempotency_key` | Optional fixed key for deliberately replaying one operation; blank generates a fresh key per send |

Editable request bodies are JSON. IDs in URL paths are encoded automatically. Optional list filters and fact
deletion's `cascade=true` query parameter are disabled in the Params tab until you select them.

Captured IDs are collection variables. Do not create same-named environment variables: they would hide the captured
values. A successful commit may already have accepted a suggestion, so settling it afterward normally returns 409.
The Explorer's happy-path assertions expect success; use the walkthrough's W43 request for an expected veto.

**Write protection:** `allow_writes=false` skips Explorer POST, PUT and DELETE requests. Enable it deliberately to
test writes. Delete requests additionally require `allow_deletes=true` and live under **Admin / Destructive - opt
in**. PUT replaces existing values; delete requests are never automatic cleanup. Reset both flags after testing.

For `record`, `commit`, `settle` and `close`, a nonblank `idempotency_key` repeats the same operation safely. Do not
reuse it for another operation in the episode; that returns 409. Opening an episode has no idempotency key. There
are no automatic retries: after a timeout inspect server state before resending, especially an open or suggest.

## Learning walkthrough

Use a new, dedicated, empty Brain with no concurrent writers. **Do not run this against the populated
`demo-support` Brain**: W00 will fail its empty-Brain assertion and stop without seeding anything.

Start another server in a terminal (choose one):

```powershell
./run-brain.ps1 -BrainName postman-demo -Port 8002
```

```bash
BRAIN_NAME=postman-demo PORT=8002 bash ./run-brain.sh
```

Duplicate the local Postman environment for this server and change:

| Variable | Value |
|---|---|
| `base_url` | `http://127.0.0.1:8002` |
| `brain_name` | `postman-demo` |
| `walkthrough_enabled` | `true` |
| `training_iterations` | `5` (integer, 3 through 100) |
| `allow_writes`, `allow_deletes` | Keep `false`; walkthrough permission is separate |

Select **Learning Walkthrough**, choose **Run folder**, and use **one Runner iteration**. The collection loops its
training steps internally; setting multiple Runner iterations would try to seed an already populated Brain.
Keep all requests selected and their order unchanged. Do not run the whole collection with write flags enabled.

| Steps | What happens |
|---|---|
| W00 | Check the Brain is empty and arm this walkthrough for this URL and Brain |
| W01-W11 | Seed facts, priors, incompatibility constraint and accepted/rejected signals; read candidates from facts |
| W12-W14 | Measure baseline and close without teaching anything |
| W20-W26 | Record scripted feedback, reject restart until cache rebuild wins, commit cache rebuild, close and learn; repeat internally |
| W30-W33 | Prove the winner changed while the curated priors stayed fixed |
| W40-W45 | Declare offline operation; show that the learned favorite is vetoed, including a refused commit with HTTP 409 |

With five training episodes, cache rebuild's score moves from `0.2` to approximately `1.2`; restart ends at
approximately `0.7`. Learned weights decay over time, so inspecting them much later can show small differences.
The 409 at W43 is an expected passing test, not a failure. Feedback is explicitly scripted, no repairs are executed,
and no LLM is called or trained.

For a slower presentation, send one step at a time. Follow the `wf_expected` collection variable or the Postman
Console's **Next walkthrough step** message. Steps sent out of order are skipped. In particular, return to W20
after W26 while training continues, and skip W23/W24 when W22 already prefers cache rebuild. Use the Runner for
automatic branching; `setNextRequest` does not navigate the interface when using Send.

Open the **Visualize** response tab for ranking requests to see candidate/prior/learned/score columns and vetoes.
Close responses show learning deltas. The **Test Results** tab shows the response assertions. The collection never
logs credentials, but Postman's own Console can expose request headers; do not share raw console exports.

Completion disarms the walkthrough and leaves facts and episodes on disk. A failed run also leaves any work already
completed; it is not rolled back. Repeating from scratch requires a new Brain name and directory, with a different
port if the previous server is still running. Never delete your existing Brain just to rerun the walkthrough.

## Compatibility and validation

The scripts require `pm.execution.skipRequest` and `pm.execution.setNextRequest`. Use a current Postman desktop app;
older runners that lack these APIs must not be used because the skip guards are a client-side convenience, not
server-side authorization. The collection was executed with Newman 6.2.1 against temporary local Brain servers.

The walkthrough runs 56 HTTP requests and 77 assertions at the default five training episodes. Additional checks
exercise disabled writes, disabled deletes, out-of-order seed refusal, read-only browsing and refusal of a nonempty
Brain. Visualization scripts run in Newman, but the desktop Visualize tab's rendering requires Postman itself.

For the underlying contract, see [neurons/README.md](../neurons/README.md). Model tracing and a general-purpose graph
browser are not provided by this collection.