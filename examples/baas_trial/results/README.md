# Trial results

| File | What it is |
|---|---|
| `report-fake.md`, `report-fake.json` | Offline run with the deterministic fake model. Every trust decision is made by the core (`neurons.trust`, policy `trust/1`) through the server's `/trust` routes. Regenerate with `python examples/baas_trial/trial.py --model fake`. It checks the mechanics only. It is not a measurement of a real model. |
| `report-claude-haiku-5-5.md`, `report-claude-haiku-5-5.json`, `live-run.log` | Live run of 2026-10-24 with Claude Haiku 5.5 and simulated customers, produced by the **earlier trial version, which applied its own private trust policy** and not the core. It is kept for comparison. It does not describe the current core. A live re-run on the core has not been done. |

All runs use simulated customers, outcomes, connector and reviewer. None uses partner data.
