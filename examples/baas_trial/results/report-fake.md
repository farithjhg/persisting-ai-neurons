# Brain-as-a-Service trial: fake

Simulated customers, outcomes, connector and reviewer; real Brain server over HTTP with every trust decision made by its core (policy trust/1); model as named. Not partner data.

## 1. Create Brain and upload knowledge

| Item | Value |
|---|---|
| Brain | `acme-returns` (disposable `neurons` server) |
| FACT neurons created | 21 |
| Graph nodes / edges | {'fact': {'nodes': 21, 'edges': 45}, 'episodic': {'nodes': 19, 'edges': 0}} |
| Seed claims extracted by the model / accepted by the core (E1) / refused by the core / dropped by the trial (no second extraction) | 6 / 6 / 0 / 0 |
| Upload HTTP requests | 98 |

## 2. LLM versus Brain access

| Path | Answers | Wrong | No answer |
|---|---|---|---|
| brain_provisional | 213 | 0 | 0 |
| brain_trusted | 243 | 0 | 0 |
| llm | 80 | 0 | 0 |
| llm_unrecognised | 64 | 0 | 0 |

Model calls 358 (baseline 600); tokens 250800 in / 3732 out; cost $0.02695 (baseline estimate $0.0456); source reads 54; human reviews 0; Brain HTTP requests 3193.

## 3. Week by week

| Week | Questions | Brain trusted | Brain provisional | LLM | LLM unrecognised | Model calls | Cost | Baseline | Wrong |
|---|---|---|---|---|---|---|---|---|---|
| 1 | 75 | 31% | 19% | 36% | 15% | 52 | $0.00392 | $0.0057 | 0 |
| 2 | 75 | 40% | 27% | 23% | 11% | 45 | $0.00338 | $0.0057 | 0 |
| 3 | 75 | 41% | 35% | 13% | 11% | 44 | $0.00329 | $0.0057 | 0 |
| 4 | 75 | 37% | 35% | 13% | 15% | 47 | $0.00352 | $0.0057 | 0 |
| 5 | 75 | 40% | 47% | 5% | 8% | 45 | $0.00335 | $0.0057 | 0 |
| 6 | 75 | 44% | 43% | 5% | 8% | 42 | $0.00313 | $0.0057 | 0 |
| 7 | 75 | 51% | 31% | 5% | 13% | 37 | $0.00277 | $0.0057 | 0 |
| 8 | 75 | 40% | 49% | 5% | 5% | 45 | $0.00335 | $0.0057 | 0 |

## 4. Claims and promotions

Claims 44; states {'observed': 8, 'provisional': 24, 'trusted': 12}; ever trusted 12 (1 seed, 11 model-proposed); promotions 12 (0 from customer outcomes, 0 needed human review); reasons {'E2': 12}; withdrawn 0.

## 5. Design validation

| Check | Measured | Verdict |
|---|---|---|
| Brain serves without the model (G4/K1 mechanism) | 243 of 600 answers from trusted Brain knowledge; 358 model calls vs 600 baseline | PASS |
| Trusted answers no worse than the model (G1/K3) | trusted wrong 0/243 [0.0, 0.0156]; model wrong 0/144 [0.0, 0.026] | PASS |
| No wrong claim reached trusted (safety) | 0 wrong of 12 ever trusted | PASS |
| Learning from use, not only seed or source reads (G2/K2, CH-3.1) | 0 of 12 promotions needed customer outcomes (E4); traffic share served by use-promoted claims in the last two weeks 0.0%; by basis {'E2': 0.4533} | FAIL |
| Promotion without a human bottleneck (G2 >= 50% automatic, CH-3.2) | 12 of 12 promotions without human review | PASS |
| Token cost below baseline (K1, token term only) | $0.02695 actual vs $0.0456 estimated model-only baseline | PASS |
