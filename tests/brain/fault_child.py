"""A disposable writer for tests/brain/test_store_faults.py, not a test module.

Usage: python fault_child.py <repo root> <brain directory> <run>

Opens the brain with ``durable=True`` (taking its lock), then writes nodes until it is killed, printing "ok <id>" only
after each write has returned, so the parent knows exactly which writes were acknowledged. The fourth node carries a
payload of 256 KiB (one per run, so the snapshot stays small enough to reopen quickly) and every eleventh write is
followed by a ``compact``.
"""

import sys

sys.path.insert(0, sys.argv[1])

from neurons import FACT, compact, open_brain  # noqa: E402

PAYLOAD = "x" * (256 * 1024)
WRITES = 2000  # far more than the parent waits for, so a child is normally killed, not finished

directory, run = sys.argv[2], sys.argv[3]
g = open_brain(directory, durable=True)
print("held", flush=True)
for i in range(WRITES):
    node = f"r{run}:{i}"
    if i == 3:
        g.add_node(node, "note", FACT, payload=PAYLOAD)
    else:
        g.add_node(node, "note", FACT)
    print("ok " + node, flush=True)
    if i % 11 == 10:
        compact(g, directory)
g.log.close()
print("finished", flush=True)
