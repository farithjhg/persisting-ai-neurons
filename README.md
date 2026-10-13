# persisting-ai-neurons
When you work on a project with an AI agent, you generate a tremendous amount of thinking — ideas, decisions, debates, and architectural choices. You save your code with Git, but you have never saved the context and thinking behind the code — the reasoning that created it in the first place.

## Prototype: the virtual waiter

A design-validation prototype of a virtual restaurant waiter whose brain is a persistent knowledge graph. It learns from every visit and wakes up with that knowledge after a restart. The brain itself uses Python's standard library only.

```
python3 demo.py                                   # several nights of service, with restarts
python3 -m unittest discover -s tests -t tests    # test suite
python3 -m waiter_brain.server --brain ./brain    # JSON API on :8000
```

Customers are understood by Claude through the Anthropic API (`pip install -r requirements.txt`, plus
credentials such as `ANTHROPIC_API_KEY`). Without it, use `--nlu rules` for the offline keyword matcher.
The rest of the brain uses only the standard library.

### Simulated customers

`simulate.py` seats customer agents at tables. Each one scans the table's QR code and dines from arrival to payment, while the waiter acts proactively, as a real one would: it comes back to undecided tables, checks on the food, offers another drink, offers dessert once plates are finished and brings up the bill.

```
python3 simulate.py                          # four personas, offline, simulated time
python3 simulate.py --llm-customer           # Claude role-plays the guests
python3 -m waiter_brain.server --speed 60 --print-qr --nlu rules &
python3 simulate.py --http <a table's QR payload> --speed 60   # a guest over real HTTP
```

### Memory: CRUD and the orchestrator

The brain lives in a brain directory: `events.jsonl` (append-only log), `snapshot.json` and `archive/` (cold storage). Neurons and synapses have full create, read, update and delete, with protections: a dish in a visit's history can only be retired, not deleted, and an allergen still linked to food can't be deleted. The memory orchestrator periodically stores away visits nobody has used, prunes faded synapses, forgets personal data after its retention period, and compacts the log so that deleted data really leaves the disk. It also reports on its own knowledge.

```
python3 -m waiter_brain.orchestrator --brain ./brain --cycle     # one cycle, then the awareness report
python3 -m waiter_brain.server --brain ./brain --admin-token "$TOKEN"
curl -H "Authorization: Bearer $TOKEN" localhost:8000/admin/awareness
```

The admin API (`/admin/nodes`, `/admin/edges`, `/admin/visits/<id>/recall|forget`, `/admin/cycle`) is described in `waiter_brain/admin.py`.

See [docs/DESIGN_VALIDATION.md](docs/DESIGN_VALIDATION.md) for what it proves and the open design questions.
