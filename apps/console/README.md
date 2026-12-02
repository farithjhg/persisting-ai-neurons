# Brain console

A read-only, local view of the repo brain's directory (`<git common dir>/neurons/repo-brain`, or
`CONSOLE_INTERACTIONS_BRAIN` / `NEURONS_REPO_BRAIN`). It never writes, takes no token and holds no lock.

```bash
npm --prefix apps/console install   # once
npm --prefix apps/console start     # http://127.0.0.1:5173 (CONSOLE_PORT to change)
npm --prefix apps/console test
```

## Views

- **Interactions**: every MCP call on the brain, grouped by episode, newest first, with its source badge (`agent`,
  `hook`, `learn`, …), vetoes and their reasons, rankings and settles. Below: the brain's health
  (`neurons.hygiene`), tool usage, the **Lessons** table (key, lesson and its check, the commit it was proven at,
  expiry, and state: published, superseded or revoked), and the learned weights.
- **Brain map**: the brain as a graph: areas, checks, guards and constraints, signals, scopes, sessions, and lessons
  (gold diamonds; dimmed when not published). Live calls pulse through it; **Replay history** grows it again from the
  first call.

## Server

`server.mjs` serves `public/` and three GET routes: `/api/bootstrap` (the session id), `/api/interactions` and
`/api/brain-map`. It answers only on `127.0.0.1`/`localhost`, same-origin, with a strict CSP (`style-src 'self'`:
inline style attributes are blocked, so styles go in `public/style.css`). Every API call but the bootstrap needs the
`X-Console-Session` header; any other method is `405`.
