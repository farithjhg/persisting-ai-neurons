"""Persistence.

A brain directory holds:

    events.jsonl    append-only log of every change since the last snapshot (write-ahead)
    snapshot.json   the whole active brain at a point in time (sequence number ``seq``)
    archive/        cold storage: neurons moved out of active memory by the orchestrator

The snapshot carries ``"format": 1``; a snapshot without one is format 1, and any other value is refused rather
than misread. Waking up = load the snapshot, then replay the events with a higher sequence
number. Compaction writes a fresh snapshot and empties the log, which is what
makes a delete or a forget physically remove the data from disk.
"""

import json
import os
import time

from .graph import Graph

EVENTS = "events.jsonl"
SNAPSHOT = "snapshot.json"
ARCHIVE = "archive"
SNAPSHOT_FORMAT = 1


def _write_atomic(path, data):
    """Write the file completely or not at all, even across a crash."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, sort_keys=True, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


class EventLog:
    def __init__(self, path, durable=True):
        self.path = path
        self.durable = durable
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
        if not os.path.exists(self.path):
            return
        with open(self.path, encoding="utf-8") as f:
            lines = f.readlines()
        for i, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                if i == len(lines) - 1:
                    return  # torn final write after a crash: the event never happened
                raise
            self.count += 1
            yield event

    def truncate(self):
        self._file.close()
        self._file = open(self.path, "w", encoding="utf-8")
        self._file.flush()
        os.fsync(self._file.fileno())
        self.count = 0

    def close(self):
        self._file.close()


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
    """Wake the brain up: load the last snapshot, then replay what happened after it."""
    os.makedirs(directory, exist_ok=True)
    log = EventLog(os.path.join(directory, EVENTS), durable=durable)
    graph = Graph(log=None, clock=clock, half_life_days=half_life_days)
    try:
        snap_path = os.path.join(directory, SNAPSHOT)
        if os.path.exists(snap_path):
            with open(snap_path, encoding="utf-8") as f:
                snap = json.load(f)
            fmt = snap.get("format", SNAPSHOT_FORMAT)
            if type(fmt) is not int or fmt != SNAPSHOT_FORMAT:
                raise ValueError(f"{snap_path}: unknown snapshot format {fmt!r} (this version reads {SNAPSHOT_FORMAT})")
            graph.load_snapshot(snap)
        for event in log.replay():
            if event.get("seq", graph.seq + 1) > graph.seq:
                graph._apply(event)
    except Exception:
        log.close()
        raise
    graph.log = log
    graph.directory = directory
    return graph
