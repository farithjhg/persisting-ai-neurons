"""Persistence: an append-only JSON-lines event log that the brain is replayed from."""

import json
import os
import time

from .graph import Graph


class EventLog:
    def __init__(self, path, durable=True):
        self.path = path
        self.durable = durable
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self._file = open(path, "a", encoding="utf-8")

    def append(self, event):
        self._file.write(json.dumps(event, sort_keys=True, ensure_ascii=False) + "\n")
        self._file.flush()
        if self.durable:
            os.fsync(self._file.fileno())

    def replay(self):
        if not os.path.exists(self.path):
            return
        with open(self.path, encoding="utf-8") as f:
            lines = f.readlines()
        for i, line in enumerate(lines):
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                if i == len(lines) - 1:
                    return  # torn final write after a crash: the event never happened
                raise

    def close(self):
        self._file.close()


def open_brain(directory, clock=time.time, durable=True, half_life_days=30.0):
    """Wake the brain up: rebuild the graph by replaying every event ever recorded."""
    log = EventLog(os.path.join(directory, "events.jsonl"), durable=durable)
    graph = Graph(log=None, clock=clock, half_life_days=half_life_days)
    try:
        for event in log.replay():
            graph._apply(event)
    except Exception:
        log.close()
        raise
    graph.log = log
    return graph
