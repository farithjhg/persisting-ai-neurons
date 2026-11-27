"""docs/STABILITY.md's stable surface exists: removing or renaming any of it fails here first."""

import unittest
from pathlib import Path

import neurons
from neurons import EpisodeBrain, Graph
from neurons.mcp import ADMIN_TOOLS, McpServer

ROOT = Path(__file__).resolve().parents[2]
LIBRARY = ("open_brain", "compact", "verify", "inspect", "repair", "export_brain", "import_brain", "read_export",
           "Graph", "FACT", "EPISODIC", "LEARNED", "EpisodeBrain", "declare_constraint", "declare_signal", "Vetoed",
           "EpisodeClosed", "AlreadySettled", "BrainLockedError", "CorruptLogError", "CorruptSnapshotError",
           "ReadOnlyError", "LogBrokenError")
EPISODE_METHODS = ("open_episode", "record", "suggest", "commit", "withdraw", "settle", "close_episode", "episode",
                   "episodes")
GRAPH_METHODS = ("add_node", "add_edge", "set_props", "unset_props", "update_edge", "delete_node", "delete_edge",
                 "reinforce", "node", "find", "out", "inn", "edge", "paths", "effective_weight", "evidence", "stats")
TOOLS = ("brain_open_episode", "brain_record", "brain_suggest", "brain_commit", "brain_withdraw", "brain_settle",
         "brain_close_episode", "brain_get_episode", "brain_list_episodes", "brain_status", "brain_query")


class StableSurfaceTest(unittest.TestCase):
    def test_the_library(self):
        for name in LIBRARY:
            self.assertIn(name, neurons.__all__, name)
            self.assertTrue(hasattr(neurons, name), name)
        for name in EPISODE_METHODS:
            self.assertTrue(callable(getattr(EpisodeBrain, name, None)), name)
        for name in GRAPH_METHODS:
            self.assertTrue(callable(getattr(Graph, name, None)), name)

    def test_the_mcp_tools_without_admin(self):
        server = McpServer(backend=type("B", (), {"name": "x"})())
        listed = {t["name"] for t in server.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
                  ["result"]["tools"]}
        self.assertTrue(set(TOOLS) <= listed, set(TOOLS) - listed)
        self.assertFalse({t["name"] for t in ADMIN_TOOLS} & listed)

    def test_the_maintenance_commands(self):
        from neurons import maintain
        source = Path(maintain.__file__).read_text(encoding="utf-8")
        for command in ("compact", "inspect", "verify", "export", "import", "repair"):
            self.assertIn(f'sub.add_parser("{command}"', source, command)

    def test_the_contract_names_what_it_pins(self):
        text = (ROOT / "docs" / "STABILITY.md").read_text(encoding="utf-8")
        for name in LIBRARY + TOOLS:
            self.assertIn(f"`{name}`", text, name)


if __name__ == "__main__":
    unittest.main()
