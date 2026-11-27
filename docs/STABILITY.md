# Stability contract

What a user of Neurons can rely on across versions, and what may still change. `tests/brain/test_stability.py` pins
the stable names.

## Stable

Changing any of these needs a major version and a migration path.

**Library** (`import neurons`): `open_brain`, `compact`, `verify`, `inspect`, `repair`, `export_brain`,
`import_brain`, `read_export`, `Graph` (its CRUD and read methods), `FACT`, `EPISODIC`, `LEARNED`, `EpisodeBrain`
(`open_episode`, `record`, `suggest`, `commit`, `withdraw`, `settle`, `close_episode`, `episode`, `episodes`),
`declare_constraint`, `declare_signal`, and the errors `Vetoed`, `EpisodeClosed`, `AlreadySettled`,
`BrainLockedError`, `CorruptLogError`, `CorruptSnapshotError`, `ReadOnlyError`, `LogBrokenError`.

**Command line**: `python -m neurons.maintain compact|inspect|verify|export|import|repair`, and
`python -m neurons.mcp` with `--brain`, `--shared`, `--url`, `--journal`, `--tools` (the profile names `episodes`,
`knowledge`, `trust`). Tool descriptions may be reworded; tool names and arguments may not.

**MCP tools**: the episode lifecycle (`brain_open_episode`, `brain_record`, `brain_suggest`, `brain_commit`,
`brain_withdraw`, `brain_settle`, `brain_close_episode`, `brain_get_episode`, `brain_list_episodes`) and
`brain_status`, `brain_query`. Error codes: `bad_request`, `not_found`, `vetoed`, `episode_closed`,
`already_settled`, `busy`.

**HTTP**: everything under `/v1` documented in `neurons/README.md`, and the error shape `{"error", "code"}`.

## File formats

| File | Format | Compatibility |
|---|---|---|
| `events.jsonl` | one JSON event per line, `seq` and `ts`; since 0.3 each line carries `crc` (CRC-32 of the rest) and `set_props` may write `patch` events | every older log is read; a log with `patch` events needs 0.3 or later |
| `snapshot.json` | `"format": 1`; since 0.3 `checksum` (SHA-256 of the rest) | a snapshot without `format` or `checksum` is read as before; another format is refused |
| `*.neurons.gz` | `neurons.export/1`: gzip of one JSON document, sealed, holding a sealed snapshot | read by `import_brain` / `read_export` |
| `interactions.jsonl` | the MCP journal, one line per tool call | for observers; may gain fields |

A reader never guesses: an unknown format, a failed checksum or an unreadable committed line is refused with a named
error, and `repair` / `verify` explain it.

## Experimental

May change in a minor version: `neurons.hygiene` (its checks and thresholds), `neurons.consult`, `neurons.trust`, `neurons.knowledge`, the admin routes and tools,
`ColdStorage`, and everything under `examples/`, the repo brain's hooks included.
