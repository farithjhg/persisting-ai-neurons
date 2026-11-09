"""``--pack``, ``--adopt`` and ``--allow-rule-changes`` on ``python -m neurons.server`` and ``python -m neurons.mcp``:
packs are loaded into the brain after it opens and before anything is served, through the admin routes' validation;
a refusal stops the start-up with one JSON line and a clean brain directory."""

import http.client
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from contextlib import redirect_stderr
from unittest import mock

from neurons import mcp
from neurons.graph import Graph
from neurons.pack import LocalAdmin, apply_files
from neurons.store import open_brain

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ADMIN = "startup-admin-token"


def pack(pid="shop", version="1", lamp="Lamp"):
    return {"schema": "neurons.pack/1", "id": pid, "version": version,
            "facts": [{"id": "product:lamp", "type": "product", "props": {"name": lamp}},
                      {"id": "material:brass", "type": "material", "props": {}}],
            "synapses": [{"src": "product:lamp", "rel": "made_of", "dst": "material:brass"}],
            "signals": [{"id": "accepted", "on": "accepted", "relation": "recommends", "delta": 0.2}]}


class StartupTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="neurons-pack-startup-")
        self.dir = os.path.join(self.tmp, "brain")
        self.procs = []

    def tearDown(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
                p.wait(5)
            for stream in (p.stdout, p.stderr):
                if stream:
                    stream.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write(self, name, content):
        path = os.path.join(self.tmp, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(content, fh) if not isinstance(content, str) else fh.write(content)
        return path

    def env(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("NEURONS_")}
        env.update(PYTHONPATH=REPO, NEURONS_BRAIN_TOKEN="startup-brain-token", NEURONS_ADMIN_TOKEN=ADMIN)
        return env

    def manifest(self, pid="shop"):
        """The brain directory's manifest of ``pid``; opening it also proves the start-up released the lock."""
        graph = open_brain(self.dir)
        try:
            node = graph.node(f"pack:{pid}")
            return None if node is None else dict(node.props)
        finally:
            graph.log.close()

    def assert_one_error_line(self, stderr, code):
        lines = [line for line in stderr.splitlines() if line.startswith('{"ok": false')]
        self.assertEqual(len(lines), 1, stderr)
        error = json.loads(lines[0])
        self.assertEqual(error["code"], code)
        return error


class ServerStartupTest(StartupTestCase):
    def run_server(self, *args, timeout=30):
        return subprocess.run([sys.executable, "-m", "neurons.server", "--brain", self.dir, "--port", "0", *args],
                              env=self.env(), capture_output=True, text=True, timeout=timeout)

    def start(self, *args):
        p = subprocess.Popen([sys.executable, "-m", "neurons.server", "--brain", self.dir, "--port", "0", *args],
                             env=self.env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.procs.append(p)
        line = p.stdout.readline()
        self.assertTrue(line, f"no listening line; stderr: {p.stderr.read() if p.poll() is not None else ''}")
        return p, urllib.parse.urlsplit(json.loads(line)["listening"])

    def stop(self, p):
        p.send_signal(signal.SIGTERM)
        self.assertEqual(p.wait(20), 0)

    def admin_get(self, url, path):
        conn = http.client.HTTPConnection(url.hostname, url.port, timeout=10)
        try:
            conn.request("GET", f"/v1/brains/brain/admin{path}", headers={"Authorization": f"Bearer {ADMIN}"})
            r = conn.getresponse()
            return r.status, json.loads(r.read())
        finally:
            conn.close()

    def test_a_pack_is_loaded_before_the_server_answers(self):
        p, url = self.start("--pack", self.write("shop.json", pack()))
        status, fact = self.admin_get(url, "/facts/product%3Alamp")
        self.assertEqual((status, fact["props"]["name"]), (200, "Lamp"))
        self.assertEqual([e["dst"] for e in fact["out"]], ["material:brass"])
        self.stop(p)
        self.assertEqual(self.manifest()["version"], "1")
        self.assertIn('"pack": "shop"', p.stderr.read())

    def test_packs_load_in_the_order_given(self):
        first, second = self.write("v1.json", pack()), self.write("v2.json", pack(version="2", lamp="Desk lamp"))
        p, url = self.start("--pack", first, "--pack", second)
        self.assertEqual(self.admin_get(url, "/facts/product%3Alamp")[1]["props"]["name"], "Desk lamp")
        self.stop(p)
        self.assertEqual(self.manifest()["version"], "2")

    def test_reloading_an_identical_pack_writes_nothing(self):
        path = self.write("shop.json", pack())
        self.stop(self.start("--pack", path)[0])
        events = os.path.join(self.dir, "events.jsonl")
        with open(events, "rb") as fh:
            before = fh.read()
        p, _ = self.start("--pack", path)
        self.stop(p)
        with open(events, "rb") as fh:
            self.assertEqual(fh.read(), before)
        self.assertIn('"steps": 0', p.stderr.read())

    def test_a_refused_pack_exits_1_and_leaves_the_brain_closed(self):
        self.stop(self.start("--pack", self.write("shop.json", pack()))[0])
        run = self.run_server("--pack", self.write("rival.json", pack(pid="rival")))
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertEqual(run.stdout, "")  # never listened
        error = self.assert_one_error_line(run.stderr, "refused")
        self.assertTrue(any("belongs to pack 'shop'" in d for d in error["details"]))
        self.assertIsNone(self.manifest("rival"))

    def test_adopt_and_allow_rule_changes_reach_the_plan(self):
        unowned = {"schema": "neurons.pack/1", "id": "seed", "version": "1",
                   "facts": [{"id": "product:lamp", "type": "product", "props": {"name": "Lamp"}}]}
        graph = open_brain(self.dir)
        try:
            LocalAdmin(graph).call("PUT", "/facts/product%3Alamp", {"type": "product", "props": {"name": "Lamp"}})
        finally:
            graph.log.close()
        path = self.write("seed.json", unowned)
        run = self.run_server("--pack", path)
        self.assertEqual(run.returncode, 1)
        self.assertIn("load with adopt", run.stderr)
        p, url = self.start("--pack", path, "--adopt")
        self.stop(p)
        self.assertEqual(self.manifest("seed")["owns"]["fact"], ["product:lamp"])

        rule = {"schema": "neurons.pack/1", "id": "rules", "version": "1",
                "constraints": [{"id": "materials", "shape": "path", "expect": "absent", "paths": [["made_of"]],
                                 "record": "excludes_material", "engine": "constraint/v1"}]}
        self.stop(self.start("--pack", self.write("r1.json", rule))[0])
        weaker = dict(rule, version="2", constraints=[])
        r2 = self.write("r2.json", weaker)
        run = self.run_server("--pack", r2)
        self.assertEqual(run.returncode, 1)
        self.assertIn("allow_rule_changes", run.stderr)
        self.stop(self.start("--pack", r2, "--allow-rule-changes")[0])
        self.assertEqual(self.manifest("rules")["version"], "2")

    def test_an_unreadable_or_invalid_pack_exits_2(self):
        for content in ("{not json", {"schema": "neurons.pack/1", "id": "BAD", "version": "1"}):
            with self.subTest(content=content):
                run = self.run_server("--pack", self.write("bad.json", content))
                self.assertEqual(run.returncode, 2, run.stderr)
                self.assert_one_error_line(run.stderr, "invalid")
                self.manifest()  # the directory was closed: it opens again

    def test_a_declaration_the_brain_refuses_exits_2(self):
        bad = pack()
        bad["signals"][0]["on"] = "nonsense"
        run = self.run_server("--pack", self.write("bad.json", bad))
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assert_one_error_line(run.stderr, "failed")

    def test_adopt_without_a_pack_is_an_argument_error(self):
        run = self.run_server("--adopt")
        self.assertEqual(run.returncode, 2)
        self.assertIn("--pack", run.stderr)


class McpStartupTest(StartupTestCase):
    def run_mcp(self, *args, stdin=""):
        return subprocess.run([sys.executable, "-m", "neurons.mcp", *args], input=stdin, env=self.env(),
                              capture_output=True, text=True, timeout=30)

    def test_a_pack_is_loaded_before_the_first_message(self):
        call = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": "brain_status", "arguments": {}}})
        run = self.run_mcp("--brain", self.dir, "--pack", self.write("shop.json", pack()), stdin=call + "\n")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout.splitlines()[0])["id"], 1)  # stdout stays JSON-RPC only
        self.assertEqual(self.manifest()["version"], "1")

    def test_a_refused_pack_exits_1_and_leaves_the_brain_closed(self):
        self.assertEqual(self.run_mcp("--brain", self.dir, "--pack", self.write("shop.json", pack())).returncode, 0)
        run = self.run_mcp("--brain", self.dir, "--pack", self.write("rival.json", pack(pid="rival")))
        self.assertEqual(run.returncode, 1, run.stderr)
        self.assertEqual(run.stdout, "")
        self.assert_one_error_line(run.stderr, "refused")
        self.assertIsNone(self.manifest("rival"))

    def test_an_invalid_pack_exits_2(self):
        run = self.run_mcp("--brain", self.dir, "--pack", self.write("bad.json", "{not json"))
        self.assertEqual(run.returncode, 2, run.stderr)
        self.assert_one_error_line(run.stderr, "invalid")
        self.manifest()

    def test_pack_with_url_is_an_argument_error(self):
        run = self.run_mcp("--url", "http://127.0.0.1:9", "--name", "b", "--pack", self.write("shop.json", pack()))
        self.assertEqual(run.returncode, 2)
        self.assertIn("--pack", run.stderr)

    def test_packs_are_applied_before_prepare(self):
        seen = {}

        def prepare(graph):
            node = graph.node("pack:shop")
            seen["version"] = None if node is None else node.props["version"]

        paths = [self.write("v1.json", pack()), self.write("v2.json", pack(version="2"))]
        argv = ["--brain", self.dir, "--pack", paths[0], "--pack", paths[1]]
        with mock.patch.object(sys, "stdin", io.StringIO("")), redirect_stderr(io.StringIO()):
            mcp.main(argv, prepare=prepare)
        self.assertEqual(seen, {"version": "2"})

    def test_a_refusal_through_main_skips_prepare_and_closes_the_brain(self):
        self.assertEqual(self.run_mcp("--brain", self.dir, "--pack", self.write("shop.json", pack())).returncode, 0)
        prepare = mock.Mock()
        err = io.StringIO()
        with mock.patch.object(sys, "stdin", io.StringIO("")), redirect_stderr(err), \
                self.assertRaises(SystemExit) as caught:
            mcp.main(["--brain", self.dir, "--pack", self.write("rival.json", pack(pid="rival"))], prepare=prepare)
        self.assertEqual(caught.exception.code, 1)
        prepare.assert_not_called()
        self.assert_one_error_line(err.getvalue(), "refused")
        self.manifest()


class ApplyFilesTest(StartupTestCase):
    def test_apply_files_loads_in_order_and_an_identical_reload_writes_nothing(self):
        graph = Graph()
        paths = [self.write("v1.json", pack()), self.write("v2.json", pack(version="2", lamp="Desk lamp"))]
        results = apply_files(graph, paths, name="brain")
        self.assertEqual([r["version"] for r in results], ["1", "2"])
        self.assertEqual(graph.node("product:lamp").props["name"], "Desk lamp")
        seq = graph.seq
        self.assertEqual(apply_files(graph, paths[1:])[0]["steps"], [])
        self.assertEqual(graph.seq, seq)


if __name__ == "__main__":
    unittest.main()
