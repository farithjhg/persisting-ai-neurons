# persisting-ai-neurons
When you work on a project with an AI agent, you generate a tremendous amount of thinking — ideas, decisions, debates, and architectural choices. You save your code with Git, but you have never saved the context and thinking behind the code — the reasoning that created it in the first place.

## Prototype: the virtual waiter

A design-validation prototype of a virtual restaurant waiter whose brain is a persistent knowledge graph. It learns from every visit and wakes up with that knowledge after a restart. It uses Python's standard library only.

```
python3 demo.py                                   # several nights of service, with restarts
python3 -m unittest discover -s tests -t tests    # test suite
python3 -m waiter_brain.server --brain ./brain    # JSON API on :8000
```

See [docs/DESIGN_VALIDATION.md](docs/DESIGN_VALIDATION.md) for what it proves and the open design questions.
