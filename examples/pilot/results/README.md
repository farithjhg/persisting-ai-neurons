# Synthetic pilot replay results

These reports come from the synthetic fixtures (`python -m examples.pilot.fixtures DIR`), generated from the trial's
returns world. They show that the tool works. They say nothing about the Brain-as-a-Service idea, which needs a
design partner's export.

| Fixture | Verdict | Why |
|---|---|---|
| [clean](clean/report.md) | PASS | 441 labelled would-serve answers, 0 wrong; every promotion automatic; the learned share pays for itself with the fixture's made-up costs |
| [wrong-source](wrong-source/report.md) | FAIL | A stale source of record that customers cannot notice makes the Brain trust wrong refund answers; truth labels expose them |

Regenerate with:

```bash
python -m examples.pilot.fixtures fixtures/
python -m examples.pilot.replay replay --catalogue fixtures/clean/catalogue.json --transcripts fixtures/clean/transcripts.jsonl --out examples/pilot/results/clean
python -m examples.pilot.replay replay --catalogue fixtures/wrong-source/catalogue.json --transcripts fixtures/wrong-source/transcripts.jsonl --out examples/pilot/results/wrong-source
```
