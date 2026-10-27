# Pilot replay report

**Verdict: FAIL**

- wrong-rate upper bound 0.2263 exceeds 0.02 over 441 labelled answers

This replay is a screen in report-back shadow mode, not the paired expert-labelled test (K3, K4). See `examples/pilot/README.md`, "What this does not prove".

## Inputs

| Records | Keys | Labelled | Outcomes | Days | Captures refused | Answer errors |
|---|---|---|---|---|---|---|
| 1800 | 12 | 728 | 486 | 55.9 | 0 | 0 |

## Trusted hit rate (questions the Brain would have answered without the model)

| Overall | Last 14 days | Seed claims | Learned claims | Learned, last 14 days |
|---|---|---|---|---|
| 61.00% | 86.47% | 0.00% | 61.00% | 86.47% |

## Would-serve answers

| Answers | Differ from the model | Labelled | Wrong | Wrong-rate upper bound (95%) | Model wrong on the same |
|---|---|---|---|---|---|
| 1098 | 32 | 441 | 85 | 22.63% | 93 |

## Promotions

| Total | Automatic | Automatic share | With customer outcomes | Bases |
|---|---|---|---|---|
| 36 | 36 | 100.00% | 23 | E2 13, E2+E4 23 |

## Avoided model work (tenant-reported)

| Model calls | Input tokens | Output tokens | Cost |
|---|---|---|---|
| 1098 | 1041003 | 48899 | 10.98 |

## Economics (monthly, from the learned share of the last 14 days)

| Value | Cost | Net |
|---|---|---|
| 864.75 | 260.00 | 604.75 |

## Learnable share (K2 inputs): 93.94%

| Key | Answers | Accept rate | Mean weight | Askers per day | Days to 3 accepts | Learnable | Why not |
|---|---|---|---|---|---|---|---|
| exchange.allowed | 72 | 37.50% | 0.58 | 1.29 | 10.6 | yes | - |
| gift.receipt_accepted | 57 | 33.33% | 0.76 | 1.02 | 11.6 | yes | - |
| refund.processing_days | 67 | 23.88% | 0.53 | 1.20 | 19.7 | yes | - |
| returns.free_label | 279 | 27.60% | 0.62 | 4.99 | 3.5 | yes | - |
| returns.opened_accepted | 128 | 21.88% | 0.68 | 2.29 | 8.8 | yes | - |
| returns.refund_method | 202 | 0.00% | n/a | 3.61 | n/a | yes | - |
| returns.restocking_fee_pct | 108 | 25.00% | 0.53 | 1.93 | 11.8 | yes | - |
| returns.window_days | 604 | 28.48% | 0.65 | 10.81 | 1.5 | yes | - |
| shipping.delivery_days | 90 | 26.67% | 0.66 | 1.61 | 10.6 | yes | - |
| shipping.express_available | 84 | 32.14% | 0.64 | 1.50 | 9.7 | yes | - |
| support.phone_hours | 52 | 36.54% | 0.68 | 0.93 | 12.9 | no | no independent item |
| warranty.years | 57 | 49.12% | 0.62 | 1.02 | 9.6 | no | no independent item |

Thresholds: min_labelled=150, max_wrong_upper=0.02, min_automatic_share=0.5. Policy trust/1. Product readiness is not established.
