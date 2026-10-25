# Brain-as-a-Service trial: claude-haiku-5-5

Simulated customers, outcomes and reviewer; real Brain server over HTTP; model as named. Not partner data.

## 1. Create Brain and upload knowledge

| Item | Value |
|---|---|
| Brain | `acme-returns` (disposable `neurons` server) |
| FACT neurons created | 21 |
| Graph nodes / edges | {'fact': {'nodes': 21, 'edges': 45}, 'episodic': {'nodes': 1, 'edges': 0}} |
| Seed claims extracted by the model / accepted with E1 fidelity / rejected | 6 / 6 / 0 |
| Upload HTTP requests | 77 |

## 2. LLM versus Brain access

| Path | Answers | Wrong | No answer |
|---|---|---|---|
| brain_provisional | 200 | 0 | 0 |
| brain_trusted | 243 | 0 | 0 |
| llm | 93 | 0 | 0 |
| llm_unrecognised | 64 | 2 | 0 |

Model calls 372 (baseline 600); tokens 190571 in / 16471 out; cost $0.02729 (baseline estimate $0.0448); source reads 38; human reviews 1; Brain HTTP requests 695.

## 3. Week by week

| Week | Questions | Brain trusted | Brain provisional | LLM | LLM unrecognised | Model calls | Cost | Baseline | Wrong |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 75 | 31% | 19% | 36% | 15% | 54 | $0.00394 | $0.0056 | 0 |
| 2 | 75 | 40% | 27% | 23% | 11% | 47 | $0.00341 | $0.0056 | 1 |
| 3 | 75 | 41% | 35% | 13% | 11% | 46 | $0.00323 | $0.0056 | 1 |
| 4 | 75 | 37% | 35% | 13% | 15% | 51 | $0.00381 | $0.0056 | 0 |
| 5 | 75 | 40% | 47% | 5% | 8% | 46 | $0.00352 | $0.0056 | 0 |
| 6 | 75 | 44% | 43% | 5% | 8% | 42 | $0.00285 | $0.0056 | 0 |
| 7 | 75 | 51% | 23% | 13% | 13% | 37 | $0.00274 | $0.0056 | 0 |
| 8 | 75 | 40% | 40% | 15% | 5% | 48 | $0.00342 | $0.0056 | 0 |

## 4. Claims and promotions

Claims 44; states {'provisional': 25, 'trusted': 12, 'withdrawn': 1, 'observed': 6}; ever trusted 12 (1 seed, 11 learned); promotions 23 (0 from customer outcomes, 0 needed human review); reasons {'grants key: E2/E5': 12, 'ttl re-confirmed by E2': 11}; withdrawn 1.

## 5. Design validation

| Check | Measured | Verdict |
|---|---|---|
| Brain serves without the model (G4/K1 mechanism) | 243 of 600 answers from trusted Brain knowledge; 372 model calls vs 600 baseline | PASS |
| Trusted answers no worse than the model (G1/K3) | trusted wrong 0/243 [0.0, 0.0156]; model wrong 2/157 [0.0035, 0.0453] | PASS |
| No wrong claim reached trusted (safety) | 0 wrong of 12 ever trusted | PASS |
| Learning from use, not only seed or source reads (G2/K2, CH-3.1) | 0 of 23 promotions needed customer outcomes (E4); traffic share served by use-promoted claims in the last two weeks 0.0%; by basis {'source of record (E2)': 0.4533} | FAIL |
| Promotion without a human bottleneck (G2 >= 50% automatic, CH-3.2) | 23 of 23 promotions without human review | PASS |
| Token cost below baseline (K1, token term only) | $0.02729 actual vs $0.0448 estimated model-only baseline | PASS |
