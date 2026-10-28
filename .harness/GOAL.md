# Pilot replay: prove or kill the idea on one design partner's data

Goal: give the owner one offline command that replays a design partner's anonymised, already-answered transcripts
through the existing trust core in report-back shadow mode and produces a proof report with an honest verdict (PASS,
FAIL or INCONCLUSIVE), so the Brain-as-a-Service idea can be proven or killed before any multi-tenant or production
work.

Task type: feature (tooling and a measured experiment). Base: feat/live-brain-observability@d2fb49d.

## Why this and not deployment

The design (docs/BRAIN_AS_A_SERVICE.md, sections 16 and 17) says the idea is decided on a design partner's real data:
no partner data means the result is inconclusive. The cheapest test that uses partner data needs no deployment, no
model calls and no new trust policy. The partner's transcripts already hold the questions, the model's answers and
the customers' outcomes. Replaying them through the trust core shows which answers the Brain would have served
instead of calling the model, whether those answers were right, and whether trust came from use. A live pilot
(deployment, kill switch, erasure, restore drill) is the next task, and only if this verdict is PASS on real data.

## Scope

May change (new files only, outside the core):
- `examples/pilot/` (new package): input loader and validator, shadow replay, proof report and verdict, a CLI
  (`python -m examples.pilot.replay check|replay`), a deterministic synthetic fixture generator, and `README.md`.
  Standard library only. It may import `neurons` and read `examples/baas_trial/world.py` for synthetic fixtures.
- `tests/brain/test_pilot_replay.py` (new).
- `docs/BRAIN_AS_A_SERVICE.md`: the implementation status section only (a short "Pilot replay" entry and a revision
  log row). `neurons/CHANGELOG.md`: one unreleased line.

Must not change:
- Anything under `neurons/` except the one CHANGELOG line, `clients/`, `apps/`, `infra/`, `examples/baas_trial/`,
  `waiter_brain/`, and every existing test. The trust policy, roles and storage format stay exactly as at Base.
- No network access, no model or provider calls, no cloud changes, no deployment, no version bump.
- `.harness/active`, `.harness/.approved`, `approve.sh`: never touched by the agent.

## Non-goals

- Deployment, live traffic, kill switches, subject erasure, restore drills, readiness checks, metrics (next task,
  only after a PASS on partner data).
- Multi-tenant or pooled hosting, SQL storage, migration, the Brain gateway, the seed pipeline, the review queue.
- The total unverified-weight cap and key rotation (security hardening, not needed to prove the idea offline).
- Producing E1 or E3 evidence during replay (no model calls). Claims that would need them stay untrusted, so the
  replay is a lower bound on what the Brain would serve.
- The full K3 and K4 tests (paired arms, an authored arm, expert double-labelling with kappa). The replay is a
  screen that says whether those tests are worth paying for.

## Input contract (what the partner exports)

- Catalogue JSON: the keys to declare (the arguments of `declare_key`), optional grounded documents, optional seed
  claims, optional source-of-record exports per connector key (`conditions`, `value`, `at`), optional verdict
  thresholds, and optional economics inputs (cost per model call, monthly questions, monthly hosting, review hours,
  hourly rate).
- Transcripts JSONL, one answered question per line: `id`, `at` (Unix seconds or ISO 8601 UTC), `subject`
  (pseudonymous), `question`, optional `context`, optional `key`, `model_answer`, optional `outcome`
  (`accept` or `reject`), optional `verified` (true when the customer is verified), optional `truth` (an expert's
  label of the correct answer), optional `usage` (`input_tokens`, `output_tokens`).

## Interface dod.sh relies on

- `python -m examples.pilot.replay check --catalogue C --transcripts T` and
  `python -m examples.pilot.replay replay --catalogue C --transcripts T --out DIR`. `replay` writes `DIR/report.json`
  and `DIR/report.md`. `report.json` has `"verdict": {"result": "PASS" | "FAIL" | "INCONCLUSIVE", "reasons": [...]}`.
- `python -m examples.pilot.fixtures DIR` writes `DIR/<name>/catalogue.json` and `DIR/<name>/transcripts.jsonl` for
  `clean`, `wrong-source`, `tiny` and `no-economics`. The clean fixture holds at most 2,000 records.

## Acceptance criteria

AC1. Check without side effects. `python -m examples.pilot.replay check --catalogue C --transcripts T` validates both
files and prints counts (records, keys, labelled records, outcomes). A malformed line is reported by line number and
field name, never with its content. A record whose subject or id holds an email address, phone number or card number
is rejected and counted, again without echoing it. The check writes no file and exits non-zero on any error.

AC2. Shadow replay through the trust core's own rules. `replay` processes records in time order on a disposable
brain whose clock is each record's `at`, and deletes the brain afterwards. Per record it asks `answer`, records what
the Brain would have served, and never changes the recorded model answer. It captures the model answer as a claim
when the key resolved. It submits an outcome (E4) only when the record has one and the model answer equals the
claim's answer (the design's shadow attribution rule). A verified customer's outcome goes through the `reporter`
role at weight 1.0; anyone else's through the `caller` role at 0.25. Source reads (E2) come only from the catalogue's
source export, through the `connector` role, when the trust core asks for one. All writes go through
`neurons.trust.dispatch` with a role, so the core's authorization applies. No E5. Same inputs give a byte-identical
JSON report.

AC3. Proof metrics. The JSON and Markdown report holds:
- the trusted hit rate overall and over the last 14 days, split into seed and model-proposed (learned) claims
- the would-serve answers: how many, how many differ from the recorded model answer, and how many are wrong against
  `truth` labels, with a 95% Clopper-Pearson upper bound on the wrong rate
- promotions: count, share without human approval (automatic), share with customer outcomes in the basis, and counts
  per basis
- model calls, tokens and cost the Brain would have avoided, labelled tenant-reported
- K2 inputs per key (accept rate p, mean subject weight, askers per day, expected days to three weighted accepts,
  learnable or not, per section 16) and the estimated learnable share L_learn

The report holds no question text, answer text from transcripts, subject or record id: only keys, counts and rates.

AC4. Honest verdict.
- PASS only if every condition holds:
  - at least `min_labelled` would-serve answers carry a truth label (default 150)
  - the wrong-rate upper bound is at most `max_wrong_upper` (default 0.02)
  - the automatic share of promotions is at least 0.5 (G2)
  - the economics inputs are present and the learned share's monthly value exceeds hosting plus review cost
- FAIL if:
  - there are enough labels and the upper bound exceeds the limit, or
  - any trusted would-serve answer on a high-risk key has a basis without E2 or E5, or
  - the economics inputs are present and the value is at most the cost
- INCONCLUSIVE otherwise, listing every unmet condition.

Tests show PASS on a clean synthetic fixture, FAIL on a fixture whose source export is wrong for one key (wrong
trusted answers), and INCONCLUSIVE on a tiny fixture and on a fixture without economics inputs.

AC5. Documentation for the owner and the partner. `examples/pilot/README.md` has these sections:
- "Data export": fields, anonymisation, and what must not be included
- "Run"
- "Reading the verdict"
- "What this does not prove": live latency, deployment, the authored arm (K4), expert double-labelling, E1 and E3,
  and that a PASS on synthetic data proves only the tool

The design's implementation status mentions `examples/pilot` and states that product readiness is not established.

AC6. Scope guard. `neurons/` (except the CHANGELOG line), `clients/`, `infra/`, `examples/baas_trial/` and every
existing test are unchanged against Base, both committed and in the working tree. `examples/pilot/` imports nothing
that reaches the network.
