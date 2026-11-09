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

One process at a time owns a brain directory. ``open_brain`` takes an exclusive, non-blocking lock on the sidecar file
``brain.lock`` before it reads or repairs anything and holds it until ``graph.log.close()``; a second opener, in another
process or in the same one, gets ``BrainLockedError`` and touches nothing. The operating system drops the lock when the
holding process dies, so a killed holder never leaves a stale lock.
"""

import json
import os
import threading
import time

from .graph import Graph

EVENTS = "events.jsonl"
SNAPSHOT = "snapshot.json"
ARCHIVE = "archive"
TORN = EVENTS + ".torn."
LOCK = "brain.lock"
SNAPSHOT_FORMAT = 1
# Windows locks a byte range, and a locked range cannot be read by anyone else. The lock file stays empty and the range
# lies far beyond its content, so every file of a held brain stays readable.
_LOCK_OFFSET = 1 << 30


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
                                  f"was not opened and nothing was changed")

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
            fd = os.open(os.path.join(directory, LOCK), os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o644)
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
    """Write the file completely or not at all, even across a crash."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, sort_keys=True, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _fsync_directory(directory):
    """Make a truncation or a new file in ``directory`` durable (POSIX; Windows cannot fsync a directory)."""
    if os.name == "nt":
        return
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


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
            events.append(json.loads(line.decode("utf-8")))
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
            fd = os.open(forensic, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0))
            break
        except FileExistsError:
            number += 1
    with os.fdopen(fd, "wb") as f:
        f.write(tail)
        f.flush()
        os.fsync(f.fileno())
    with open(path, "r+b") as f:
        f.truncate(end)
        f.flush()
        os.fsync(f.fileno())
    _fsync_directory(os.path.dirname(os.path.abspath(path)))


class EventLog:
    def __init__(self, path, durable=True, lock=None):
        self.path = path
        self.durable = durable
        self._lock = lock  # the directory lock this log releases when it is closed
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.count = 0  # events in the file
        self._file = open(path, "a", encoding="utf-8")

    def append(self, event):
        self._file.write(json.dumps(event, sort_keys=True, ensure_ascii=False) + "\n")
        self._file.flush()
        if self.durable:
            os.fsync(self._file.fileno())
        self.count += 1

    def replay(self):
        """The committed events, in order. A torn tail is never applied; a corrupt committed line raises."""
        events, _end, _tail = _scan(self.path)
        for event in events:
            self.count += 1
            yield event

    def truncate(self):
        self._file.close()
        self._file = open(self.path, "w", encoding="utf-8")
        self._file.flush()
        os.fsync(self._file.fileno())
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


def compact(graph, directory):
    """Snapshot the active brain and empty the log. After this, deleted and
    archived data no longer exists anywhere in the log or snapshot."""
    with graph.lock:
        graph.flush_activity()
        _write_atomic(os.path.join(directory, SNAPSHOT), dict(graph.to_snapshot(), format=SNAPSHOT_FORMAT))
        # A crash right here is safe: the log's events all have seq <= the snapshot's, so they're skipped.
        if graph.log is not None:
            graph.log.truncate()


def open_brain(directory, clock=time.time, durable=True, half_life_days=30.0):
    """Wake the brain up: load the last snapshot, then replay what happened after it.

    The directory is locked first (``BrainLockedError`` if another open brain holds it). A torn tail of the log is
    kept in ``events.jsonl.torn.<n>`` and cut off before anything is written; a corrupt committed line raises
    ``CorruptLogError`` and leaves every file as it was. A refused open releases the lock. Once replayed, the brain
    protects what its loaded packs' manifests protect (see ``neurons.pack.apply_protection``)."""
    os.makedirs(directory, exist_ok=True)
    lock = _DirectoryLock(directory)
    path = os.path.join(directory, EVENTS)
    try:
        events, end, tail = _scan(path)  # refuses corruption before any file is touched
        _repair(path, end, tail)
        log = EventLog(path, durable=durable, lock=lock)
    except BaseException:
        lock.release()
        raise
    try:
        graph = Graph(log=None, clock=clock, half_life_days=half_life_days)
        snap_path = os.path.join(directory, SNAPSHOT)
        if os.path.exists(snap_path):
            with open(snap_path, encoding="utf-8") as f:
                snap = json.load(f)
            fmt = snap.get("format", SNAPSHOT_FORMAT)
            if type(fmt) is not int or fmt != SNAPSHOT_FORMAT:
                raise ValueError(f"{snap_path}: unknown snapshot format {fmt!r} (this version reads {SNAPSHOT_FORMAT})")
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
    from .pack import apply_protection  # here: neurons.pack runs as a script too (python -m neurons.pack)

    apply_protection(graph)  # what the loaded packs protect
    return graph
