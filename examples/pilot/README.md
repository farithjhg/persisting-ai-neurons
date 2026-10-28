# Pilot replay

Prove or kill the Brain-as-a-Service idea on one design partner's data before building anything multi-tenant.

The partner's transcripts already hold the questions, the model's answers and the customers' outcomes. The replay
feeds them, in time order, through the real trust core (`neurons.trust`) in report-back shadow mode. For every
question it records what the Brain would have answered instead of calling the model, whether that answer was right,
and whether trust came from use. Then it gives a verdict: PASS, FAIL or INCONCLUSIVE.

It runs offline: no network, no model calls, no deployment. The brain lives in memory and is discarded. Only the two
report files are written. They hold keys, counts and rates, never question text, answers, subjects or record ids.

## Data export

The partner sends two files.

**`catalogue.json`** describes the questions the Brain may learn:

| Section | Required | Content |
|---|---|---|
| `keys` | yes | One entry per question key, with the arguments of `TrustBrain.declare_key`: `fields` (the conditions the answer depends on), `risk` (`low`, `medium`, `high`), optional `grants`, `connector`, `patterns` (the question phrasings that resolve to the key), `template`, `ttl_days`, `scope` (`tenant` or `subject`; only tenant keys count as learnable), `constraints` and `item` |
| `sources` | no | Per connector key, an export from the system of record: `[{"conditions": {...}, "value": ..., "at": ...}]`. The replay reads it only when the trust core asks for a source read, and never an entry whose `at` is after the question |
| `seed` | no | Claims the partner already documents: `[{"key", "conditions", "answer"}]` |
| `documents` | no | Grounded documents (`id`, `revision`, `text`, optional `source_of_record`) |
| `thresholds` | no | Overrides of `min_labelled` (150), `max_wrong_upper` (0.02) and `min_automatic_share` (0.5) |
| `economics` | no | `cost_per_model_call`, `monthly_questions`, `monthly_hosting`, `review_hours`, `hourly_rate`. Without them the verdict cannot be PASS |

**`transcripts.jsonl`** holds one answered question per line:

| Field | Required | Content |
|---|---|---|
| `id` | yes | A unique record id |
| `at` | yes | Unix seconds, or ISO 8601 with a UTC offset (`2026-01-05T10:00:00Z`) |
| `subject` | yes | A pseudonymous customer id |
| `question` | yes | The customer's question as asked |
| `model_answer` | yes | The answer the model gave, normalised to the key's answer value (`30`, `"store_credit"`, `true`) |
| `context` | no | The condition values the app knew (`{"country": "ES", "category": "sale"}`) |
| `key` | no | The key, when the app already knows it. Without it the question is resolved through the catalogue's `patterns` |
| `outcome` | no | `accept` or `reject`, when the customer reacted |
| `verified` | no | `true` when the customer was verified (their outcome then weighs 1.0 instead of 0.25) |
| `truth` | no | An expert's label of the correct answer; `null` or absent means unlabelled. The verdict needs at least `min_labelled` (default 150) labelled would-serve answers |
| `usage` | no | `input_tokens` and `output_tokens` of the model call |

Anonymise before export:

- Subjects and record ids must be pseudonyms. An email address, phone number or card number in either is rejected.
  Avoid long digit runs, which look like phone numbers: hash the customer id (for example the first 16 hex
  characters of a salted SHA-256) rather than sending `1234567`.
- Mask personal data in question text. The trust core also refuses answers holding an email address, phone number
  or card number; such captures are counted, not stored.
- Do not include names, addresses, order numbers, payment details or free-text agent notes.

## Run

```bash
python -m examples.pilot.replay check --catalogue catalogue.json --transcripts transcripts.jsonl
python -m examples.pilot.replay replay --catalogue catalogue.json --transcripts transcripts.jsonl --out results/
```

`check` validates both files and prints counts. Lines end with a line feed (`\n` or `\r\n`). Numbers must fit a
64-bit float. Every problem is reported by line number and field name, never with
its content, and nothing is written. `replay` writes `results/report.json` and `results/report.md`, and prints the
verdict and its reasons.

To try the tool without partner data:

```bash
python -m examples.pilot.fixtures fixtures/
python -m examples.pilot.replay replay --catalogue fixtures/clean/catalogue.json --transcripts fixtures/clean/transcripts.jsonl --out results/
```

The fixtures are synthetic, generated from the trial's returns world (`examples/baas_trial/world.py`): `clean`,
`wrong-source` (a stale source of record that customers cannot notice), `tiny` and `no-economics`. The synthetic
report is in [results/](results/).

## Reading the verdict

- **PASS** needs every condition:
  - at least `min_labelled` would-serve answers carry a truth label
  - the 95% one-sided Clopper-Pearson upper bound on their wrong rate is at most `max_wrong_upper`
  - at least `min_automatic_share` of promotions needed no human approval. The replay never submits a human review
    (E5), so in a replay this share is 1.0 by construction whenever anything is promoted. PASS therefore rests on the
    other three conditions; the share becomes informative only once real reviews are in the evidence.
  - the learned claims' monthly value (their share of the last 14 days' questions x `monthly_questions` x
    `cost_per_model_call`) exceeds hosting plus review cost

  PASS means the paid next step is worth doing: the expert-labelled, paired pilot of the design (K3, K4).

  The thresholds in `catalogue.json` override the defaults and are printed at the end of every report. Only tighten
  them: a looser bar (for example a higher `max_wrong_upper`) makes a PASS mean less, so read the thresholds line
  before trusting a verdict.
- **FAIL** means the data already shows harm or a loss:
  - the wrong-rate bound exceeds the limit with enough labels
  - a trusted answer on a high-risk key had no source read or review behind it
  - the learned share costs more than it saves

  Read the reasons, fix the catalogue or the sources, and run again. A FAIL that persists after one fix iteration is
  strong evidence against the idea and the screen's stop signal; the design's formal kill test is the paired K3.
- **INCONCLUSIVE** lists every unmet condition, usually too few truth labels or missing economics inputs. Label more
  would-serve answers or add the costs, then run again.

The main numbers:

- **Trusted hit rate:** the share of questions the Brain would have answered without the model. It is split into seed
  claims and learned (model-proposed) claims, overall and for the last 14 days.
- **Would-serve answers:** how many there were, how many differ from the model's own answer, how many are wrong
  against truth labels, and how often the model was wrong on those same labelled questions.
- **Promotions:** what made claims trusted. `E2` is a source read. `E2+E4` is a source read plus matured customer
  accepts, which is learning from use.
- **Avoided model work:** the model calls, tokens and cost avoided, as reported by the tenant.
- **K2 inputs:** per key, the accept rate, mean customer weight, askers per day and expected days to three weighted
  accepts. Together they give the estimated learnable share of traffic (design section 16).

## What this does not prove

- **The idea, when run on synthetic data.** A PASS on the fixtures proves only that the tool works. The verdict means
  something only on a design partner's real export.
- **Live behaviour:** latency, availability, deployment, operations, isolation between tenants.
- **The design's full tests.** It does not compare the Brain with an authored stack (K4) or a cheaper router. It does
  not run the paired non-inferiority test at the stated power (K3). It does not double-label with Cohen's kappa.
  Truth labels are taken as given.
- **Seed grounding and cross-model checks.** The replay makes no model calls, so it produces no grounding (E1) or
  cross-family verification (E3). Claims that would need them stay untrusted, so the hit rate is a lower bound.
- **Fresh traffic.** Shadow mode captures every model answer, including those for questions the Brain would have
  answered. A live system calls the model only on misses, so it gathers that evidence more slowly. And when the
  Brain's answer differs from the model's, customers only ever reacted to the model's, so the Brain's answer gets no
  outcome; only truth labels judge it.
- **Counts per record.** The K2 inputs count records, not distinct customers: askers per day is records per day, and
  the mean weight is taken over accepting records.
- **Customers who cannot tell.** Customer outcomes protect only where customers can notice a wrong answer. A stale
  source of record that customers cannot notice is caught only by truth labels; the `wrong-source` fixture shows it.

Product readiness is not established.
