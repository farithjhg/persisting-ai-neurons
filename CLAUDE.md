# CLAUDE.md

Guidance for Claude Code (and any AI agent) working in this repository.

## Rule #1 — Zero external libraries

**This project uses no third-party libraries, packages, frameworks or SDKs. Everything is built from scratch.**

- The only permitted dependency is the **standard library of the project's language** and the operating system it runs on.
- Do **not** add package-manager dependencies (no `npm install`, `pip install`, `cargo add`, `go get`, vendored code, git submodules, CDN scripts, etc.).
- If a capability is needed — graph storage, indexing, parsing, serialization, hashing, HTTP/JSON-RPC, CLI argument parsing, testing helpers, a text search engine — **write it in this repo**.
- Do not copy external source code into the repo to get around this rule. Implement it ourselves, understand it, own it.
- Tests also follow this rule: use the language's built-in test tooling or a hand-written test harness in this repo.
- When proposing a solution, never suggest "just use library X". Propose how to build it.
- If something truly cannot be done without an external dependency, **stop and ask** the user before doing anything.

## Project vision

When you work on a project with an AI agent, you produce a lot of thinking: ideas, decisions, debates and architectural choices. Git saves the code but not the reasoning that created it. This project saves that reasoning.

**Everything is based on graphs: each user interaction adds knowledge to a persistent knowledge graph.**

- **Nodes** are units of knowledge, for example Idea, Decision, Alternative, Debate, Constraint, Requirement, Question, Code symbol, Session, Actor (human or agent).
- **Edges** are typed relationships, for example `derived_from`, `rejected_in_favor_of`, `implemented_by`, `contradicts`, `supersedes`, `discussed_in`, `depends_on`.
- **Every interaction** (prompt, response, edit, decision) is turned into nodes and edges and merged into the graph. Duplicates are merged, conflicts are flagged, and every change has a timestamp so the history of the thinking can be replayed.
- Agents and humans **query the graph** for answers such as "why does X exist?", "what did we decide about Y, and what has changed since?" and "what depends on this decision?"

The exact node and edge types will be refined together with the user's use case. Do not hard-code them prematurely.

## Reference: AI-NEURON (https://ai-neuron.org)

We studied AI-NEURON, a persistent memory layer for AI coding agents. Ideas worth reusing, all reimplemented by us:

- **Local-first storage**: raw data stays on the user's machine.
- **Sanitization**: remove secrets, credentials and keys before anything leaves the machine or reaches an LLM.
- **MCP / JSON-RPC 2.0 over stdio** so agents can query memory with tools. We write the protocol layer ourselves.
- **Writing memory into agent files** such as `CLAUDE.md`, `.cursorrules` and `NEURON_CONTEXT.md`.
- **Sending only what changed** instead of whole files, to save tokens.
- **Loop detection** that stops runaway agents (for example, repeated identical writes within a time window).
- **Digests**: human-readable summaries of recent activity.

Where we differ: AI-NEURON is centered on code (syntax trees, a symbol index, an activity log). This project is centered on **reasoning** and stores it as a **graph**. Code symbols are just one kind of node.

## Working conventions

- Keep the core (graph model, storage, query) independent of any specific agent or IDE integration.
- Prefer simple, readable implementations first. Optimize only when measured.
- Every new from-scratch component gets its own tests.
