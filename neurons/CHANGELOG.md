# Changelog

All notable changes to the `neurons` package. The format follows [Keep a Changelog](https://keepachangelog.com/), and
the package follows [Semantic Versioning](https://semver.org/) (see the stability policy in [README.md](README.md)).

## 0.1.0 — unreleased (tagged `v0.1.0` after the pull request merges)

First release as an installable library.

### Added
- The episode API (`neurons.episodes`, exported from `neurons`):
  - `declare_constraint` (the `path_hits_record` shape) and `declare_signal`, both stored as FACT neurons.
  - `EpisodeBrain` with `open_episode`, `record`, `suggest`, `commit`, `withdraw`, `settle`, `close_episode`,
    `episode` and `episodes`.
  - Idempotency keys that survive restarts.
  - The errors `Vetoed`, `EpisodeClosed` and `AlreadySettled`.
- `neurons.__version__`.
- The snapshot's `"format": 1`. `open_brain` reads a snapshot without a format as format 1 and refuses any other value.
- `neurons/README.md`, with install instructions, a quick start, the API and the stability policy, as the package's long
  description.

### Already present before this release
- The graph: three layers, reinforcement with decay, long-term memory after enough distinct episodes, and evidence
  counting.
- Write-ahead persistence, snapshots and compaction.
- Cold storage.
- Masking of card numbers, phone numbers and email addresses.
