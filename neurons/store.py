"""Persistence.

A brain directory holds:

    events.jsonl    append-only log of every change since the last snapshot (write-ahead)
    snapshot.json   the whole active brain at a point in time (sequence number ``seq``)
    archive/        cold storage: neurons moved out of active memory by the orchestrator

The snapshot carries ``"format": 1``; a snapshot without one is format 1, and any other value is refused rather
than misread. Waking up = load the snapshot, then replay the events with a higher sequence
number. Compaction writes a fresh snapshot and empties the log, which is what
makes a delete or a forget physically remove the data from disk.

A line of the log is committed only when it ends with a newline; an append returns only after its whole line is
written (and fsync'd when durable). Bytes after the last newline are a torn tail left by a crash mid-write: they are
never applied. Opening the brain copies them to ``events.jsonl.torn.<n>`` for forensics and truncates the log to its
last committed line, so the next append starts on a fresh line. A committed line that is not JSON is corruption, not a
crash: opening refuses with ``CorruptLogError`` and rewrites nothing.

The brain holds customer data, so a directory the brain creates is owner-only (0700) and every file it writes is
owner-only (0600); opening a brain also takes group and other access off the files it already has. A failed append
(a full disk, say) cuts the log back to where the line began, so a half-written line never becomes the start of the
next one; if even that cut fails, the log refuses every later append until the brain is reopened.

Nothing compacts on its own: ``compact(graph)`` (``python -m neurons.maintain compact --brain DIR`` for a stopped brain,
the admin route ``POST /v1/brains/<name>/admin/compact``, or the MCP admin tool ``brain_compact``) is how a deleted
or forgotten value leaves the disk.

``open_brain(directory, read_only=True)`` reads a brain another process holds: no lock, no repair, nothing written; a
write raises ``ReadOnlyError``. It reads the snapshot and the log again if a compaction ran between the two reads.
``python -m neurons.maintain inspect --brain DIR`` prints such a reading as JSON (stats and learned weights).

A committed line that can't be read or applied makes ``open_brain`` refuse. ``python -m neurons.maintain repair --brain
DIR`` finds the first such line and, with ``--apply``, moves it and everything after it to ``events.jsonl.corrupt.<n>``
and cuts the log back to the last good line, so the brain opens with every event before the damage.

On macOS ``fsync`` leaves data in the drive's cache; durable writes there use ``F_FULLFSYNC``, which reaches the disk.

Integrity: every log line carries ``crc``, the CRC-32 of the rest of the line, and the snapshot carries ``checksum``,
the SHA-256 of the rest of it. A line or snapshot whose check fails is corruption (``CorruptLogError`` /
``CorruptSnapshotError``), however valid its JSON: a flipped bit in a value is caught, not loaded. Lines and
snapshots written before checksums existed have none and load as before. ``python -m neurons.maintain verify`` checks
a brain without the lock.

One process at a time owns a brain directory. ``open_brain`` takes an exclusive, non-blocking lock on the sidecar file
``brain.lock`` before it reads or repairs anything and holds it until ``graph.log.close()``; a second opener, in another
process or in the same one, gets ``BrainLockedError`` and touches nothing. The operating system drops the lock when the
holding process dies, so a killed holder never leaves a stale lock.
"""

import hashlib
import json
import os
import sys
import threading
import time
import zlib

from .graph import Graph

if os.name != "nt":
    import fcntl
    _FULLFSYNC = getattr(fcntl, "F_FULLFSYNC", None) if sys.platform == "darwin" else None
else:
    _FULLFSYNC = None

EVENTS = "events.jsonl"
SNAPSHOT = "snapshot.json"
ARCHIVE = "archive"
TORN = EVENTS + ".torn."
CORRUPT = EVENTS + ".corrupt."
LOCK = "brain.lock"
SNAPSHOT_FORMAT = 1
# Windows locks a byte range, and a locked range cannot be read by anyone else. The lock file stays empty and the range
# lies far beyond its content, so every file of a held brain stays readable.
_LOCK_OFFSET = 1 << 30
FILE_MODE = 0o600
DIR_MODE = 0o700
_BINARY = getattr(os, "O_BINARY", 0)


class CorruptSnapshotError(ValueError):
    """``snapshot.json`` doesn't match its own checksum."""


class ReadOnlyError(PermissionError):
    """A write to a brain opened with ``read_only=True``."""


class LogBrokenError(OSError):
    """An append failed and the log could not be cut back to its last whole line: no more appends until a reopen."""


class BrainLockedError(RuntimeError):
    """The brain directory is held by another open brain, in this process or another one."""

    def __init__(self, directory):
        self.directory = directory
        super().__init__(f"{directory}: the brain is already open in another process or connection; close it there "
                         f"first (lock file {LOCK})")


class CorruptLogError(json.JSONDecodeError):
    """A committed line of the event log is not valid JSON. The message names the log and its 1-based line."""

    def __init__(self, path, line, error):
        super().__init__(error.msg, error.doc, error.pos)
        self.path, self.line = path, line
        self.lineno = line  # the line of the log; colno and pos stay those within that line
        ValueError.__init__(self, f"{path}: line {line} of the event log is not valid JSON ({error.msg}); the brain "
                                  f"was not opened and nothing was changed (python -m neurons.maintain repair --brain "
                                  f"<dir> shows what a repair would keep)")

    def __reduce__(self):
        return CorruptLogError, (self.path, self.line, json.JSONDecodeError(self.msg, self.doc, self.pos))


_held = set()  # real paths of the directories this process holds: a second open here is refused even where the
_held_guard = threading.Lock()  # OS lock is per process (POSIX locks on NFS) or per handle


class _DirectoryLock:
    """An exclusive, non-blocking lock on ``<directory>/brain.lock``; ``release`` is idempotent."""

    def __init__(self, directory):
        self.directory = directory
        self.key = os.path.normcase(os.path.realpath(directory))
        with _held_guard:
            if self.key in _held:
                raise BrainLockedError(directory)
            _held.add(self.key)
        self.fd = None
        try:
            fd = os.open(os.path.join(directory, LOCK), os.O_RDWR | os.O_CREAT | _BINARY, FILE_MODE)
            try:
                if os.name == "nt":
                    import msvcrt
                    os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                raise BrainLockedError(directory) from None
            self.fd = fd
        except BaseException:
            with _held_guard:
                _held.discard(self.key)
            raise

    def release(self):
        fd, self.fd = self.fd, None
        if fd is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                os.lseek(fd, _LOCK_OFFSET, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass  # closing the descriptor below drops the lock anyway
        finally:
            os.close(fd)
            with _held_guard:
                _held.discard(self.key)


def _write_atomic(path, data):
    """Write the file completely or not at all, even across a crash: owner-only, synced, renamed into place, and the
    rename itself synced, so nothing that follows (a log truncation) can reach the disk before the new file does."""
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _BINARY, FILE_MODE)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, sort_keys=True, ensure_ascii=False)
        f.flush()
        _fsync(f.fileno())
    os.replace(tmp, path)
    _fsync_directory(os.path.dirname(os.path.abspath(path)))


def _owner_only(directory):
    """Take group and other access off the brain's files already in ``directory`` (POSIX; a no-op on Windows)."""
    if os.name == "nt":
        return
    for name in os.listdir(directory):
        if name in (EVENTS, SNAPSHOT, LOCK) or name.startswith(TORN):
            path = os.path.join(directory, name)
            mode = os.stat(path).st_mode & 0o777
            if mode & 0o077:
                os.chmod(path, mode & 0o700)


def _fsync(fd):
    """Sync ``fd`` to the disk itself: on macOS ``os.fsync`` stops at the drive's cache and ``F_FULLFSYNC`` doesn't; a
    file system without it (some network mounts) gets ``os.fsync``."""
    if _FULLFSYNC is not None:
        try:
            fcntl.fcntl(fd, _FULLFSYNC)
            return
        except OSError:
            pass
    os.fsync(fd)


def _fsync_directory(directory):
    """Make a truncation or a new file in ``directory`` durable (POSIX; Windows cannot fsync a directory)."""
    if os.name == "nt":
        return
    fd = os.open(directory, os.O_RDONLY)
    try:
        _fsync(fd)
    finally:
        os.close(fd)


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


def _line(event):
    """One log line: the event and the CRC-32 of its canonical JSON."""
    body = _canonical(event)
    return _canonical(dict(event, crc=zlib.crc32(body.encode("utf-8")))) + "\n"


def _decode(line):
    """The event of one committed line, its checksum checked and removed. ValueError (a JSONDecodeError for bad JSON)
    when it can't be trusted; UnicodeDecodeError when it isn't UTF-8."""
    event = json.loads(line.decode("utf-8"))
    if not isinstance(event, dict):
        raise json.JSONDecodeError("not a JSON object", "", 0)
    if "crc" in event:
        crc = event.pop("crc")
        if crc != zlib.crc32(_canonical(event).encode("utf-8")):
            raise json.JSONDecodeError("checksum mismatch: the line was changed after it was written", "", 0)
    return event


def _seal(snapshot):
    """The snapshot with ``checksum``: the SHA-256 of its canonical JSON without it."""
    snapshot = {k: v for k, v in snapshot.items() if k != "checksum"}
    return dict(snapshot, checksum=hashlib.sha256(_canonical(snapshot).encode("utf-8")).hexdigest())


def _unseal(snapshot, path):
    if "checksum" in snapshot:
        if _seal(snapshot)["checksum"] != snapshot["checksum"]:
            raise CorruptSnapshotError(f"{path}: the snapshot doesn't match its checksum; it was changed after it was "
                                       f"written")
        snapshot = {k: v for k, v in snapshot.items() if k != "checksum"}
    return snapshot


def _scan(path):
    """Read the log as bytes: (committed events, byte offset where committed lines end, torn tail bytes).
    Raises CorruptLogError for a committed line that is not JSON."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        return [], 0, b""
    end = raw.rfind(b"\n") + 1
    events = []
    for number, line in enumerate(raw[:end].split(b"\n")[:-1], 1):
        if not line.strip():
            continue
        try:
            events.append(_decode(line))
        except UnicodeDecodeError as error:
            raise CorruptLogError(path, number, json.JSONDecodeError(f"not UTF-8 ({error.reason})", "", 0)) from None
        except json.JSONDecodeError as error:
            raise CorruptLogError(path, number, error) from None
    return events, end, raw[end:]


def _repair(path, end, tail):
    """Keep a torn tail in a new forensic file, then cut the log back to its last committed line."""
    if not tail:
        return
    number = 1
    while True:
        forensic = os.path.join(os.path.dirname(path), f"{TORN}{number}")
        try:
            fd = os.open(forensic, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY, FILE_MODE)
            break
        except FileExistsError:
            number += 1
    with os.fdopen(fd, "wb") as f:
        f.write(tail)
        f.flush()
        _fsync(f.fileno())
    with open(path, "r+b") as f:
        f.truncate(end)
        f.flush()
        _fsync(f.fileno())
    _fsync_directory(os.path.dirname(os.path.abspath(path)))


class EventLog:
    def __init__(self, path, durable=True, lock=None):
        self.path = path
        self.durable = durable
        self._lock = lock  # the directory lock this log releases when it is closed
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.count = 0  # events in the file
        self.broken = None  # why appends are refused, after a failed append that could not be undone
        self._file = self._open("a")

    def _open(self, mode):
        flags = os.O_WRONLY | os.O_CREAT | _BINARY | (os.O_APPEND if mode == "a" else os.O_TRUNC)
        return os.fdopen(os.open(self.path, flags, FILE_MODE), mode, encoding="utf-8")

    def append(self, event):
        """Write one line, or nothing: a failed write or sync cuts the file back to where the line began, so the next
        append never continues a half-written line (which would make the log unreadable on the next open)."""
        if self.broken is not None:
            raise LogBrokenError(f"{self.path}: the event log refuses writes until the brain is reopened "
                                 f"({self.broken})")
        line = _line(event)
        start = os.fstat(self._file.fileno()).st_size
        try:
            self._file.write(line)
            self._file.flush()
            if self.durable:
                _fsync(self._file.fileno())
        except BaseException as error:
            self._undo(start, error)
            raise
        self.count += 1

    def _undo(self, start, error):
        """Drop whatever part of a failed line reached the file; if that fails too, refuse later appends."""
        try:
            self._file.close()  # discards the buffer; a flush that fails here is the same failure again
        except OSError:
            pass
        try:
            with open(self.path, "r+b") as f:
                f.truncate(start)
                f.flush()
                _fsync(f.fileno())
            self._file = self._open("a")
        except OSError as undo:
            self.broken = f"{type(error).__name__}: {error}; cutting the line back failed: {undo}"

    def replay(self):
        """The committed events, in order. A torn tail is never applied; a corrupt committed line raises."""
        events, _end, _tail = _scan(self.path)
        for event in events:
            self.count += 1
            yield event

    def truncate(self):
        self._file.close()
        self._file = self._open("w")
        self._file.flush()
        _fsync(self._file.fileno())
        self._file.close()
        self._file = self._open("a")
        self.count = 0

    def close(self):
        """Close the file and release the brain directory's lock. Idempotent."""
        try:
            if not self._file.closed:
                self._file.close()
        finally:
            lock, self._lock = self._lock, None
            if lock is not None:
                lock.release()


class ReadOnlyLog:
    """The log of a brain opened read-only: every write is refused before anything changes, in memory or on disk."""

    durable = False
    broken = None

    def __init__(self, path):
        self.path = path
        self.count = 0

    def append(self, event):
        raise ReadOnlyError(f"{self.path}: this brain was opened read-only")

    def truncate(self):
        raise ReadOnlyError(f"{self.path}: this brain was opened read-only")

    def close(self):
        """Nothing to release: a read-only brain takes no lock and holds no file open."""


class ColdStorage:
    """Long-term memory on disk: one file per archived group of neurons."""

    def __init__(self, directory):
        self.dir = os.path.join(directory, ARCHIVE)
        os.makedirs(self.dir, exist_ok=True)

    def _path(self, key):
        return os.path.join(self.dir, key.replace(":", "_") + ".json")

    def put(self, key, payload):
        _write_atomic(self._path(key), dict(payload, key=key))

    def get(self, key):
        try:
            with open(self._path(key), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return None

    def delete(self, key):
        try:
            os.remove(self._path(key))
            return True
        except FileNotFoundError:
            return False

    def keys(self):
        out = []
        for name in sorted(os.listdir(self.dir)):
            if name.endswith(".json"):
                with open(os.path.join(self.dir, name), encoding="utf-8") as f:
                    out.append(json.load(f)["key"])
        return out

    def find(self, node_id):
        """Which archived group holds this node (None if it isn't archived)."""
        for key in self.keys():
            if node_id == key or node_id.startswith(key + ":"):
                return key
        return None


def compact(graph, directory=None):
    """Snapshot the active brain and empty the log. After this, deleted and archived data no longer exists anywhere in
    the log or snapshot. ``directory`` defaults to the one the brain was opened from. Returns what was done:
    ``{"seq", "events_removed", "snapshot_bytes"}``."""
    directory = directory if directory is not None else getattr(graph, "directory", None)
    if directory is None:
        raise ValueError("compact needs the brain's directory: this brain was not opened from one")
    with graph.lock:
        graph.flush_activity()
        path = os.path.join(directory, SNAPSHOT)
        _write_atomic(path, _seal(dict(graph.to_snapshot(), format=SNAPSHOT_FORMAT)))
        # A crash right here is safe: the snapshot's rename is synced, and the log's events all have seq <= its seq.
        removed = 0
        if graph.log is not None:
            removed = graph.log.count
            graph.log.truncate()
        return {"seq": graph.seq, "events_removed": removed, "snapshot_bytes": os.path.getsize(path)}


def _read_snapshot(snap_path):
    """The snapshot as a dict, or None when there is none; an unknown format raises ValueError."""
    try:
        with open(snap_path, encoding="utf-8") as f:
            snap = json.load(f)
    except FileNotFoundError:
        return None
    fmt = snap.get("format", SNAPSHOT_FORMAT)
    if type(fmt) is not int or fmt != SNAPSHOT_FORMAT:
        raise ValueError(f"{snap_path}: unknown snapshot format {fmt!r} (this version reads {SNAPSHOT_FORMAT})")
    return _unseal(snap, snap_path)


def _stamp(path):
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return None
    return st.st_ino, st.st_size, st.st_mtime_ns


def _open_read_only(directory, clock, half_life_days, attempts=5):
    """A brain read without its lock. A compaction between reading the snapshot and the log shows up as a changed
    snapshot or a gap in the sequence numbers; both are read again then."""
    if not os.path.isdir(directory):
        raise FileNotFoundError(f"{directory}: no such brain directory")
    snap_path, path = os.path.join(directory, SNAPSHOT), os.path.join(directory, EVENTS)
    for _ in range(attempts):
        before = _stamp(snap_path)
        snap = _read_snapshot(snap_path)
        events, _end, _tail = _scan(path)  # a torn tail, or a line still being written, is never applied
        if _stamp(snap_path) != before:
            continue
        base = snap["seq"] if snap else 0
        newer = [e for e in events if e.get("seq", base + 1) > base]
        if newer and newer[0].get("seq", base + 1) != base + 1:
            continue
        graph = Graph(log=None, clock=clock, half_life_days=half_life_days)
        if snap is not None:
            graph.load_snapshot(snap)
        for event in newer:
            graph._apply(event)
        log = ReadOnlyLog(path)
        log.count = len(events)
        graph.log, graph.directory, graph.read_only = log, directory, True
        return graph
    raise RuntimeError(f"{directory}: the brain kept changing while it was read; try again")


def open_brain(directory, clock=time.time, durable=True, half_life_days=30.0, read_only=False):
    """Wake the brain up: load the last snapshot, then replay what happened after it.

    The directory is locked first (``BrainLockedError`` if another open brain holds it). A torn tail of the log is
    kept in ``events.jsonl.torn.<n>`` and cut off before anything is written; a corrupt committed line raises
    ``CorruptLogError`` and leaves every file as it was. A refused open releases the lock.

    ``read_only=True`` takes no lock and changes no file, so it works while another process holds the brain: the
    directory must exist, a torn tail is skipped rather than repaired, and every write raises ``ReadOnlyError``."""
    if read_only:
        return _open_read_only(directory, clock, half_life_days)
    os.makedirs(directory, mode=DIR_MODE, exist_ok=True)
    lock = _DirectoryLock(directory)
    path = os.path.join(directory, EVENTS)
    try:
        _owner_only(directory)
        events, end, tail = _scan(path)  # refuses corruption before any file is touched
        _repair(path, end, tail)
        log = EventLog(path, durable=durable, lock=lock)
    except BaseException:
        lock.release()
        raise
    try:
        graph = Graph(log=None, clock=clock, half_life_days=half_life_days)
        snap = _read_snapshot(os.path.join(directory, SNAPSHOT))
        if snap is not None:
            graph.load_snapshot(snap)
        for event in events:
            log.count += 1
            if event.get("seq", graph.seq + 1) > graph.seq:
                graph._apply(event)
    except BaseException:
        log.close()
        raise
    graph.log = log
    graph.directory = directory
    graph.read_only = False
    return graph


def inspect(graph):
    """What a brain holds, as plain data: its sequence number, counts per layer, the events in its log, and every
    LEARNED synapse with its stored weight, the weight it ranks with now (decayed by age) and its evidence."""
    from .graph import LEARNED
    with graph.lock:
        learned = [{"src": e.src, "rel": e.rel, "dst": e.dst, "weight": e.weight,
                    "effective": graph.effective_weight(e.src, e.rel, e.dst, LEARNED), "peak": e.peak,
                    "evidence": graph.evidence(e.src, e.rel, e.dst), "updated_at": e.updated_at}
                   for e in graph.edges.values() if e.layer == LEARNED]
        learned.sort(key=lambda x: (-abs(x["effective"]), x["src"], x["rel"], x["dst"]))
        return {"seq": graph.seq, "stats": graph.stats(), "events_in_log": graph.log.count if graph.log else 0,
                "now": graph.clock(), "learned": learned}


EXPORT_FORMAT = "neurons.export/1"


def verify(directory):
    """Check a brain without its lock or a write: the snapshot's checksum, every log line's checksum and JSON, and a
    full replay. Returns ``{"ok", "problems", "events", "checked_lines", "unchecked_lines", "torn_tail_bytes",
    "snapshot"}``; ``unchecked_lines`` were written before line checksums existed."""
    report = {"ok": True, "problems": [], "events": 0, "checked_lines": 0, "unchecked_lines": 0,
              "torn_tail_bytes": 0, "snapshot": "absent"}
    snap_path = os.path.join(directory, SNAPSHOT)
    try:
        with open(snap_path, encoding="utf-8") as f:
            sealed = "checksum" in json.load(f)
        _read_snapshot(snap_path)
        report["snapshot"] = "checked" if sealed else "unchecked"
    except FileNotFoundError:
        pass
    except ValueError as error:  # bad JSON, unknown format, or a checksum that doesn't match
        report["problems"].append(f"snapshot: {error}")
    try:
        with open(os.path.join(directory, EVENTS), "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        raw = b""
    end = raw.rfind(b"\n") + 1
    report["torn_tail_bytes"] = len(raw) - end
    for number, line in enumerate(raw[:end].split(b"\n")[:-1], 1):
        if not line.strip():
            continue
        try:
            _decode(line)
        except ValueError as error:
            report["problems"].append(f"{EVENTS} line {number}: {getattr(error, 'msg', error)}")
            break
        report["events"] += 1
        report["checked_lines" if b'"crc":' in line else "unchecked_lines"] += 1
    if not report["problems"]:
        try:
            _open_read_only(directory, time.time, 30.0)
        except Exception as error:  # an event that can't be replayed
            report["problems"].append(f"replay: {type(error).__name__}: {error}"[:300])
    report["ok"] = not report["problems"]
    return report


def _knowledge(snapshot):
    """The snapshot without episodes: EPISODIC neurons and synapses, and what touches them, and activity."""
    from .graph import EPISODIC
    nodes = [n for n in snapshot["nodes"] if n["layer"] != EPISODIC]
    kept = {n["id"] for n in nodes}
    edges = [e for e in snapshot["edges"] if e["layer"] != EPISODIC and e["src"] in kept and e["dst"] in kept]
    return dict(snapshot, nodes=nodes, edges=edges, activity={})


def export_brain(graph, path, knowledge_only=False):
    """Write the brain to one gzip-compressed, self-describing file: format, Neurons version, when, sequence number,
    counts, and the snapshot, sealed with a SHA-256 over everything. ``knowledge_only`` leaves the episodes out (facts,
    rules and learned weights stay). Owner-only, written atomically. Returns the file's description."""
    import gzip
    from . import __version__
    with graph.lock:
        snapshot = dict(graph.to_snapshot(), format=SNAPSHOT_FORMAT)
    if knowledge_only:
        snapshot = _knowledge(snapshot)
    layers = sorted({n["layer"] for n in snapshot["nodes"]})
    archive = _seal({"format": EXPORT_FORMAT, "neurons": __version__, "created": time.time(), "seq": snapshot["seq"],
                     "knowledge_only": bool(knowledge_only), "layers": layers,
                     "counts": {"nodes": len(snapshot["nodes"]), "edges": len(snapshot["edges"])},
                     "brain": _seal(snapshot)})
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | _BINARY, FILE_MODE)
    with os.fdopen(fd, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, compresslevel=9) as f:
        f.write(_canonical(archive).encode("utf-8"))
    with open(tmp, "rb") as f:
        _fsync(f.fileno())
    os.replace(tmp, path)
    _fsync_directory(os.path.dirname(os.path.abspath(path)))
    return {k: v for k, v in archive.items() if k != "brain"} | {"bytes": os.path.getsize(path)}


def read_export(path):
    """The archive of ``export_brain``, both checksums checked (``CorruptSnapshotError`` if either fails)."""
    import gzip
    with gzip.open(path, "rb") as f:
        archive = json.loads(f.read().decode("utf-8"))
    if not isinstance(archive, dict) or archive.get("format") != EXPORT_FORMAT:
        raise ValueError(f"{path}: not a {EXPORT_FORMAT} file")
    archive = _unseal(archive, path)
    archive["brain"] = _unseal(archive["brain"], path + " (brain)")
    return archive


def import_brain(path, directory):
    """Restore an export into ``directory``, which must hold no brain yet: the snapshot is written (sealed), then the
    brain is opened to prove it loads. Returns ``inspect`` of the restored brain."""
    archive = read_export(path)
    os.makedirs(directory, mode=DIR_MODE, exist_ok=True)
    lock = _DirectoryLock(directory)
    try:
        for name in (EVENTS, SNAPSHOT):
            target = os.path.join(directory, name)
            if os.path.exists(target) and os.path.getsize(target) > 0:
                raise FileExistsError(f"{directory} already holds a brain ({name}); import into an empty directory")
        _write_atomic(os.path.join(directory, SNAPSHOT), _seal(archive["brain"]))
    finally:
        lock.release()
    graph = open_brain(directory)
    try:
        return inspect(graph)
    finally:
        graph.log.close()


def repair(directory, apply=False):
    """Find the first committed line of the log that can't be read or applied on top of the snapshot. With ``apply``,
    move it and every line after it to a new ``events.jsonl.corrupt.<n>`` and cut the log back to the last good line;
    without, change nothing. Everything before the damage is a valid history, so the brain opens with all of it. Takes
    the brain's lock (``BrainLockedError`` while another process holds it). Returns a report."""
    lock = _DirectoryLock(directory)
    try:
        path = os.path.join(directory, EVENTS)
        try:
            with open(path, "rb") as f:
                raw = f.read()
        except FileNotFoundError:
            raw = b""
        end = raw.rfind(b"\n") + 1
        graph = Graph(log=None)
        snap = _read_snapshot(os.path.join(directory, SNAPSHOT))
        if snap is not None:
            graph.load_snapshot(snap)
        offset, lines, damage = 0, raw[:end].split(b"\n")[:-1], None
        for number, line in enumerate(lines, 1):
            if line.strip():
                try:
                    event = _decode(line)
                    if event.get("seq", graph.seq + 1) > graph.seq:
                        graph._check(event)
                        graph._apply(event)
                except Exception as error:  # any line the brain could not replay
                    damage = {"line": number, "reason": f"{type(error).__name__}: {error}"[:300]}
                    break
            offset += len(line) + 1
        report = {"lines": len(lines), "damaged": damage is not None, "first_bad": damage,
                  "lines_kept": (damage["line"] - 1) if damage else len(lines),
                  "bytes_moved": (end - offset) if damage else 0, "torn_tail_bytes": len(raw) - end,
                  "applied": False, "moved_to": None}
        if damage and apply:
            number = 1
            while os.path.exists(os.path.join(directory, f"{CORRUPT}{number}")):
                number += 1
            moved = os.path.join(directory, f"{CORRUPT}{number}")
            fd = os.open(moved, os.O_WRONLY | os.O_CREAT | os.O_EXCL | _BINARY, FILE_MODE)
            with os.fdopen(fd, "wb") as f:
                f.write(raw[offset:])  # the damaged line, the lines after it and any torn tail, byte for byte
                f.flush()
                _fsync(f.fileno())
            with open(path, "r+b") as f:
                f.truncate(offset)
                f.flush()
                _fsync(f.fileno())
            _fsync_directory(os.path.abspath(directory))
            report.update(applied=True, moved_to=os.path.basename(moved))
        return report
    finally:
        lock.release()

