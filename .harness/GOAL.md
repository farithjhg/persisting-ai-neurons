# Storage Integrity (torn log tail and single-writer ownership)

Make a brain directory safe against a crash mid-write and against a second writer, so that no acknowledged write is lost and a brain never becomes unopenable, without changing the on-disk format.

Task type: bug fix (two data-loss defects in `neurons/store.py`) with a bounded fault test.
Base: feat/live-brain-observability@9f16f6c (trust core COMPLETE; `neurons/store.py` and its tests are identical to e2d2908, where the probes were first run).
Phase: storage integrity, the first production-readiness phase after the automatic trust core (owner-approved phased plan). Evidence boundaries, erasure, operations and the readiness command are later phases with their own contracts.

## Defects (reproduced on Base with disposable temp-dir probes, 2026-10-25)

1. **Torn final line is skipped but never truncated.** `EventLog.replay` ignores an unparsable final line, but `open_brain` opened the log in append mode first, so the next event is written onto the end of the torn bytes. Reproduction: write node `n:1`; append `{"seq":` to `events.jsonl`; reopen; write node `n:2` (the write returns, so it is acknowledged); reopen: `n:2` is gone. Write `n:3` and `n:4`; reopen: `JSONDecodeError: Expecting ',' delimiter: line 2 column 1`, and the brain refuses to open.
2. **No single-writer ownership.** Two `open_brain()` calls on one directory both write. Reproduction: process A opens and writes `a:1` (seq 1); process B opens the same directory and writes `b:1` (seq 2); A writes `a:2` (seq 2 again). On disk: seq 1, 2, 2. On reopen `a:2` is lost because its seq is not above the replayed seq. Two opens in one process behave the same. ECS `desired_count = 1` with `deployment_maximum_percent = 100` only mitigates this; the storage layer has no lock.

## Scope

May change:
- `neurons/store.py`: torn-tail repair, a named corruption error, an exclusive directory lock.
- `neurons/__init__.py`: export `BrainLockedError` and `CorruptLogError` additively.
- `neurons/server.py` and `neurons/mcp.py`: only their `main()` functions, to turn `BrainLockedError` into a one-line error and a non-zero exit.
- New tests: `tests/brain/test_store_integrity.py`, `tests/brain/test_store_lock.py`, `tests/brain/test_store_faults.py` (with a non-test helper such as `tests/brain/fault_child.py`), `tests/server/test_durable.py`.
- `tests/server/support.py`: an additive `durable` keyword on `Running`, default `False`, so every existing caller is unchanged.
- Docs: `neurons/README.md` (persistence section), `neurons/CHANGELOG.md` (unreleased), `docs/DEPLOY_AWS.md` (EFS lock note).

Must not change:
- The on-disk data format: event lines in `events.jsonl` (same keys, one JSON object per line, written in text mode as today, so CRLF on Windows and LF on POSIX), `snapshot.json` (format 1, same keys), `archive/`. Only new sidecar files are allowed: one lock file and the forensic copies of torn tails. Older code ignores both.
- `Graph` semantics, `compact`, `ColdStorage`, `KnowledgeBrain`, `TrustBrain`, `EpisodeBrain`, `waiter_brain/`, `apps/console/`, `.harness/next/`, `infra/`, `Dockerfile`, credentials, live brain directories.
- Existing tests. Never remove, skip or weaken one. `tests/brain/test_store.py` and `tests/test_graph.py` must pass unchanged, including their `assertRaises(json.JSONDecodeError)` for mid-file corruption.
- `.harness/active`, `.harness/.approved`, `approve.sh` (human only); this GOAL and dod.sh after approval.

## Contract

- **Committed line.** A line of `events.jsonl` is committed only when it ends with a newline (`\n`). Bytes after the last newline are a torn tail: never applied, whether or not they parse. An append only returns after its whole line, newline included, is written (and fsync'd when `durable=True`), so every acknowledged write is a committed line.
- **Repair on open.** After taking the lock and before replay and any write, `open_brain` copies a non-empty torn tail byte for byte to a new file `events.jsonl.torn.<n>` in the brain directory (fsync'd, never overwriting an existing one), then truncates `events.jsonl` to the end of its last newline and fsyncs it. On POSIX it also fsyncs the directory.
- **Mid-file corruption.** A committed line that is not valid JSON raises `neurons.CorruptLogError`, a subclass of `json.JSONDecodeError`, whose message names the log path and the 1-based line number (`line N`). Nothing in the directory is rewritten and no forensic file is created.
- **Single writer.** `open_brain` takes an exclusive, non-blocking OS lock on a sidecar lock file in the brain directory: `msvcrt.locking` on Windows, `fcntl.flock` on POSIX, plus a process-local registry of held directories so a second open in the same process is refused even where the OS lock is per process (NFS). The lock is taken before anything is read or repaired and is held until `graph.log.close()`. A second opener, in another process or in the same one, gets `neurons.BrainLockedError` (a `RuntimeError`) whose message names the directory, and touches no file. The lock is released on close (close is idempotent), when the open is refused (format, corruption or any other error), and by the OS when the holding process dies, so a killed holder never leaves a stale lock. Every file in a held brain directory, the lock file included, stays readable as UTF-8 text by other readers: `tests/test_privacy.py` reads every file in the directory, and on Windows a `msvcrt.locking` lock on byte 0 makes that read fail with `PermissionError` (seen with a disposable prototype), so the locked byte range must lie beyond the lock file's content.
- **Forensic files and erasure.** `events.jsonl.torn.<n>` files hold bytes of an event that was never applied, so `compact` does not remove them. The README says so, and the later erasure phase must cover them.
- **CLI.** `python -m neurons.server --brain D` and `python -m neurons.mcp --brain D` on a held directory exit non-zero with one line on stderr naming the directory and no traceback.

## Acceptance Criteria

1. **Torn tail.** `tests/brain/test_store_integrity.py` reproduces defect 1 exactly as above, was seen failing on Base, and now passes: every acknowledged write survives any number of reopen-and-write cycles, the torn bytes are in `events.jsonl.torn.<n>`, every remaining line of `events.jsonl` is committed and parses, and a CRLF line torn between `\r` and `\n` is treated as torn.
2. **Mid-file corruption.** A non-JSON committed line in the middle of the log raises `CorruptLogError` naming the path and `line N`; the directory's files are byte-identical afterwards and no forensic file appears; the existing mid-file tests still pass unchanged.
3. **Single writer.** `tests/brain/test_store_lock.py` reproduces defect 2 across two processes (seen failing on Base) and now proves: a second opener in another process and in the same process gets `BrainLockedError` naming the directory; every file in a held directory can be read as UTF-8 text by another process; after `log.close()` the directory opens again; a refused open (bad snapshot format, mid-file corruption) leaves the directory unlocked; after the holder process is killed the directory opens and holds every write the holder acknowledged; the server and MCP CLIs exit non-zero on a held brain with a one-line message and no traceback.
4. **Format compatibility.** A format-1 directory written by Base (snapshot without a `format` key; event lines with CRLF and with LF endings) opens to the expected state, and its `snapshot.json` and `events.jsonl` are byte-identical after open and close; a node event written by the new code has exactly Base's keys; `SNAPSHOT_FORMAT` is still 1.
5. **Fault test.** `tests/brain/test_store_faults.py` runs 50 disposable child processes on one brain directory with `durable=True`. Each child takes the lock, writes nodes (some with payloads of at least 256 KiB, with a `compact` now and then) and prints each id only after its write returns; the parent kills it (TerminateProcess / SIGKILL) at a random point drawn from a fixed, printed seed. In at least 10 runs the parent then appends a random-length prefix of a valid event line to simulate a torn write. After every run the brain opens, contains every acknowledged id, and one more write survives two reopens. At least 45 of the 50 children die by the kill, not by finishing. The test asserts its own wall time is under 120 s.
6. **HTTP durable variant and docs.** `tests/server/test_durable.py` serves a brain with `durable=True` (through `Running(durable=True)`), writes through the HTTP API, restarts, and reads the writes back; while the server holds the brain, a child process gets `BrainLockedError`. `neurons/README.md` and `neurons/CHANGELOG.md` describe the torn-tail repair, the lock and both errors; `docs/DEPLOY_AWS.md` marks advisory locks on EFS as UNVERIFIED and names the deployed check. `bash .harness/dod.sh` passes with no skipped test.

## UNVERIFIED (needs a deployed check, outside dod)

Advisory locks on AWS EFS. EFS is NFSv4.1; on Linux, `flock` on NFS is emulated with whole-file POSIX byte-range locks, so it excludes other processes and hosts but not a second open in the same process (hence the process-local registry). Not established: whether a second ECS task on the same EFS access point is refused, and how long a lock held by a task that died without closing (host or network loss rather than process death) survives before the NFS lease expires. With `deployment_minimum_healthy_percent = 0` a replacement task could start while that lease is still held, fail to open, and count against the deployment circuit breaker. Deployed check: open the brain from a running task, try a second open from `ecs exec` in the same task and from a second task, then stop the first task with SIGKILL and time how long until a new task opens the brain.

## Non-Goals

Storage redesign (SQLite/PostgreSQL), multiple writers or replication, waiting or retrying for a held lock and lease handling (decided after the EFS check), infrastructure or deployment-config changes, power-loss guarantees beyond what fsync gives (Windows cannot fsync a directory), running the EFS check itself, the later readiness phases, and the known Windows failures of the SIGTERM CLI tests and `test_a_taken_port_exits_non_zero`.
