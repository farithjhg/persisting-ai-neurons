# Trial results

| File | What it is |
|---|---|
| `report-claude-haiku-5-5.md`, `report-claude-haiku-5-5.json` | Live run of 2026-10-25 with Claude Haiku 5.5, 600 questions, budget cap USD 1, actual cost $0.02566. Every trust decision is made by the core (`neurons.trust`, policy `trust/1`) through the server's `/trust` routes. |
| `report-fake.md`, `report-fake.json` | Offline run with the deterministic fake model through the same core. Regenerate with `python examples/baas_trial/trial.py --model fake`. It checks the mechanics only, and it is not a measurement of a real model. |
| `live-run.log` | Console output of the earlier live run of 2026-10-24, made by the trial version that applied its own private trust policy. The report files of that run were replaced by the 2026-10-25 run and remain in git history (commit `8b1c341`). |

All runs use simulated customers, outcomes, connector and reviewer. None uses partner data, so none measures accuracy
on real traffic.
