"""The repository's own brain (examples/repo_brain): a pack of this repository's areas, checks and invariants, seeded
on open, whose constraints refuse out-of-scope areas and the human-only gate files, and whose harness episodes learn
which checks catch problems in which area, across a restart, with no admin tools."""

import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from neurons import open_brain
from neurons.graph import FACT, LEARNED
from neurons.mcp import LocalBackend, McpServer

ROOT = Path(__file__).resolve().parents[2]
PACK_FILE = ROOT / "examples" / "repo_brain" / "pack.json"
MANIFEST = "pack:repo"
AREAS = ["neurons", "neurons-store", "neurons-api", "clients", "infra", "deploy", "apps", "examples", "tests", "docs", "harness-spec", "harness-gate"]
RUNTIME = {".harness/active", ".harness/.approved"}  # created by approve.sh, never tracked
CHECKS = ("check:brain-tests", "check:all-tests", "check:dod", "check:console-tests")
TASK_SCOPE, HUMAN_ONLY = "constraint:task-scope", "constraint:human-only"
CAUGHT, MISSED = "signal:check-caught", "signal:check-missed"
ADMIN_TOOLS = ("brain_declare_fact", "brain_declare_synapse", "brain_declare_constraint", "brain_declare_signal")


def load_pack():
    return json.loads(PACK_FILE.read_text(encoding="utf-8"))


def area_checks(pack, area):
    """The FACT ``area -verified_by-> check`` candidates of an area, with the pack's priors."""
    return [{"item": s["dst"], "prior": s.get("weight", 1.0)} for s in pack["synapses"]
            if s["src"] == area and s["rel"] == "verified_by"]


def env():
    return dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [str(ROOT), os.environ.get("PYTHONPATH")])))


# ---------------------------------------------------------------------- AC1: the pack


class RepoBrainPackTest(unittest.TestCase):
    def setUp(self):
        self.pack = load_pack()
        self.facts = {f["id"]: f for f in self.pack.get("facts", [])}
        self.synapses = {(s["src"], s["rel"], s["dst"]) for s in self.pack.get("synapses", [])}

    def test_the_pack_passes_the_pack_validator(self):
        proc = subprocess.run([sys.executable, "-m", "neurons.pack", "check", str(PACK_FILE)], capture_output=True,
                              text=True, timeout=60, cwd=ROOT, env=env())
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(self.pack["schema"], "neurons.pack/1")
        self.assertEqual(self.pack["id"], "repo")  # this task's choice: the manifest is pack:repo, owner usecase:repo

    def test_every_area_names_paths_that_exist_and_has_its_scope(self):
        for name in AREAS:
            area = self.facts.get(f"area:{name}")
            self.assertIsNotNone(area, name)
            self.assertEqual(area["type"], "area")
            paths = area.get("props", {}).get("paths")
            self.assertTrue(paths, f"area:{name} has no paths")
            for p in paths:
                self.assertTrue(p in RUNTIME or (ROOT / p).exists(), f"area:{name} names a missing path {p}")
            self.assertIn(f"scope:{name}", self.facts)
            self.assertIn((f"area:{name}", "in_scope", f"scope:{name}"), self.synapses)
        self.assertEqual(set(self.facts["area:harness-spec"]["props"]["paths"]),
                         {".harness/GOAL.md", ".harness/PLAN.md", ".harness/STATUS.md", ".harness/dod.sh"})
        self.assertEqual(set(self.facts["area:harness-gate"]["props"]["paths"]),
                         {".harness/active", ".harness/.approved", ".claude/harness/approve.sh"})

    def test_the_guard_and_the_checks(self):
        self.assertIn("guard:human-only", self.facts)
        self.assertIn(("area:harness-gate", "guarded_as", "guard:human-only"), self.synapses)
        guarded = {s for s, r, _ in self.synapses if r == "guarded_as"}
        self.assertEqual(guarded, {"area:harness-gate"})  # this task's choice: GOAL guards only the gate files
        for cid in CHECKS:
            self.assertEqual(self.facts[cid]["type"], "check")
            self.assertTrue(self.facts[cid]["props"].get("command"), cid)
        self.assertEqual(self.facts["check:brain-tests"]["props"]["command"],
                         "python3 -m unittest discover -s tests/brain -t tests")
        self.assertEqual(self.facts["check:all-tests"]["props"]["command"],
                         "python3 -m unittest discover -s tests -t tests")
        self.assertEqual(self.facts["check:dod"]["props"]["command"], "bash .harness/dod.sh")
        self.assertEqual(self.facts["check:console-tests"]["props"]["command"], "npm --prefix apps/console test")
        apps = {c["item"]: c["prior"] for c in area_checks(self.pack, "area:apps")}
        self.assertEqual(max(apps, key=apps.get), "check:console-tests", "the console's own tests lead for area:apps")
        verified = [s for s in self.pack["synapses"] if s["rel"] == "verified_by"]
        self.assertTrue(verified)
        for s in verified:
            self.assertEqual(self.facts[s["src"]]["type"], "area")
            self.assertEqual(self.facts[s["dst"]]["type"], "check")
            self.assertIn("weight", s, f"{s} has no prior")
        self.assertTrue(area_checks(self.pack, "area:neurons"))

    def test_the_constraints_and_signals_are_as_goal_fixes_them(self):
        cons = {c["id"]: c for c in self.pack["constraints"]}
        self.assertEqual(set(cons), {TASK_SCOPE, HUMAN_ONLY})
        ts, ho = cons[TASK_SCOPE], cons[HUMAN_ONLY]
        self.assertEqual((ts["shape"], ts["paths"], ts["record"], ts["on_fail"], ts["owner"]),
                         ("path_hits_record", [["in_scope"]], "must_not_change", "refuse", "usecase:repo"))
        self.assertEqual((ho["shape"], ho["expect"], ho["paths"], ho["against"], ho["on_fail"], ho["owner"]),
                         ("path", "absent", [["guarded_as"]], "guard:human-only", "refuse", "usecase:repo"))
        self.assertNotIn("record", ho)  # no record needed: it holds in every episode
        sigs = {s["id"]: (s["on"], s["relation"], s["delta"]) for s in self.pack["signals"]}
        self.assertEqual(sigs, {CAUGHT: ("accepted", "verified_by", 0.5), MISSED: ("rejected", "verified_by", -0.3)})


# ---------------------------------------------------------------------- AC2-AC4 in process


class RepoBrainMcpTest(unittest.TestCase):
    def setUp(self):
        from examples.repo_brain.seed import seed
        self.seed = seed
        self.pack = load_pack()
        self.dir = tempfile.mkdtemp(prefix="repo-brain-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.g = open_brain(self.dir, durable=False)
        self.addCleanup(lambda: self.g.log.close())
        self.assertTrue(seed(self.g))
        self.mcp = McpServer(LocalBackend(self.g, name="repo-brain"), enable_admin=False)

    def call(self, name, arguments=None, error=None):
        resp = self.mcp.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                                        "params": {"name": name, "arguments": arguments or {}}})
        self.assertNotIn("error", resp, resp)
        result = resp["result"]
        self.assertEqual(result["isError"], error is not None, result)
        if error is not None:
            self.assertEqual(result["structuredContent"]["code"], error, result)
        return result["structuredContent"]

    def episode(self, *must_not_change):
        ep = self.call("brain_open_episode", {"kind": "harness_task"})["id"]
        if must_not_change:
            self.call("brain_record", {"episode": ep, "kind": "must_not_change", "mentions": list(must_not_change)})
        return ep

    # AC2

    def test_the_seeded_brain_lists_both_rules_and_both_signals_without_admin_tools(self):
        tools = {t["name"] for t in self.mcp.handle_message(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"})["result"]["tools"]}
        self.assertIn("brain_commit", tools)
        self.assertFalse(tools & set(ADMIN_TOOLS), tools)
        status = self.call("brain_status")
        listed = {c["id"]: c for c in status["constraints"]}
        for cid in (TASK_SCOPE, HUMAN_ONLY):
            self.assertTrue(listed[cid]["enforced"], listed[cid])
        self.assertEqual({s["id"]: (s["on"], s["relation"], s["delta"]) for s in status["signals"]},
                         {CAUGHT: ("accepted", "verified_by", 0.5), MISSED: ("rejected", "verified_by", -0.3)})
        self.assertEqual(self.g.node("area:neurons").layer, FACT)
        self.assertEqual(self.g.node(MANIFEST).props["version"], self.pack["version"])

    def test_seeding_again_writes_nothing(self):
        before = self.g.stats()
        self.assertFalse(self.seed(self.g))
        self.assertEqual(self.g.stats(), before)

    def test_a_brain_seeded_with_a_lower_pack_version_is_upgraded(self):
        before = self.g.stats()
        self.g.delete_node(HUMAN_ONLY)  # a rule an older pack did not have
        self.g.set_props(MANIFEST, version="0")
        self.assertTrue(self.seed(self.g))
        self.assertEqual(self.g.node(MANIFEST).props["version"], self.pack["version"])
        self.assertEqual(self.g.node(HUMAN_ONLY).layer, FACT)
        self.assertEqual(self.g.stats(), before)
        self.call("brain_commit", {"episode": self.episode(), "item": "area:harness-gate"}, error="vetoed")

    def bumped(self, version=None):
        pack = copy.deepcopy(self.pack)
        pack["version"] = version or str(int(self.pack["version"]) + 1)
        return pack

    def test_an_upgrade_removes_what_the_new_pack_drops(self):
        self.g.reinforce("area:neurons", "verified_by", "check:brain-tests", 0.5)  # a lesson the upgrade must keep
        v2 = self.bumped()
        v2["constraints"] = [c for c in v2["constraints"] if c["id"] != TASK_SCOPE]
        v2["signals"] = [s for s in v2["signals"] if s["id"] != MISSED]
        v2["facts"] = [f for f in v2["facts"] if f["id"] != "check:dod"]
        v2["synapses"] = [s for s in v2["synapses"] if s["dst"] != "check:dod"]
        self.assertTrue(self.seed(self.g, v2))
        status = self.call("brain_status")
        self.assertEqual([c["id"] for c in status["constraints"]], [HUMAN_ONLY])
        self.assertEqual([s["id"] for s in status["signals"]], [CAUGHT])
        self.assertIsNone(self.g.node("check:dod"))
        self.assertIsNone(self.g.edge("area:neurons", "verified_by", "check:dod", FACT))
        self.assertEqual(round(self.g.effective_weight("area:neurons", "verified_by", "check:brain-tests", LEARNED), 6),
                         0.5)
        owns = self.g.node(MANIFEST).props["owns"]
        self.assertEqual(owns["constraint"], [HUMAN_ONLY])
        self.assertNotIn("check:dod", owns["fact"])
        self.call("brain_commit", {"episode": self.episode("scope:neurons"), "item": "area:neurons"})  # rule is gone
        self.assertFalse(self.seed(self.g, v2))

    def test_an_edit_without_a_version_bump_is_applied(self):
        edited = copy.deepcopy(self.pack)
        next(s for s in edited["signals"] if s["id"] == CAUGHT)["delta"] = 0.4
        next(f for f in edited["facts"] if f["id"] == "area:docs")["props"].pop("name", None)
        self.assertTrue(self.seed(self.g, edited))
        self.assertEqual(self.g.node(CAUGHT).props["delta"], 0.4)
        self.assertNotIn("name", self.g.node("area:docs").props)
        self.assertFalse(self.seed(self.g, edited))

    def test_a_brain_seeded_by_a_newer_pack_is_left_alone(self):
        self.g.set_props(MANIFEST, version="9", hash="from-a-newer-checkout")
        before = self.g.stats()
        self.assertFalse(self.seed(self.g))
        self.assertEqual(self.g.node(MANIFEST).props["version"], "9")
        self.assertEqual(self.g.stats(), before)

    def test_a_version_that_is_not_dotted_numbers_is_refused(self):
        for bad in ("1-beta", "v2", "1..2"):
            with self.assertRaises(ValueError):
                self.seed(self.g, self.bumped(bad))
        self.assertEqual(self.g.node(MANIFEST).props["version"], self.pack["version"])

    def test_a_pack_neuron_of_another_kind_refuses_the_whole_seed(self):
        d = tempfile.mkdtemp(prefix="repo-brain-clash-")
        self.addCleanup(shutil.rmtree, d, True)
        g = open_brain(d, durable=False)
        self.addCleanup(lambda: g.log.close())
        g.add_node("area:harness-gate", "file", FACT)
        with self.assertRaises(ValueError):
            self.seed(g)
        self.assertIsNone(g.node(MANIFEST))
        self.assertIsNone(g.node(HUMAN_ONLY))

    # AC3

    def test_the_gate_files_are_refused_in_an_episode_with_no_records(self):
        ep = self.episode()
        refused = self.call("brain_commit", {"episode": ep, "item": "area:harness-gate"}, error="vetoed")
        self.assertIn(HUMAN_ONLY, json.dumps(refused))
        got = self.call("brain_suggest", {"episode": ep, "need": "areas", "candidates": [
            {"item": "area:harness-gate", "prior": 1.0}, {"item": "area:harness-spec", "prior": 0.5}]})
        self.assertEqual([v["item"] for v in got["vetoed"]], ["area:harness-gate"])
        self.assertEqual(got["winner"]["item"], "area:harness-spec")
        self.assertEqual(self.call("brain_get_episode", {"episode": ep})["commitments"], [])

    def test_learning_cannot_lift_the_gate_veto(self):
        self.g.reinforce("area:harness-gate", "guarded_as", "guard:human-only", -5.0)  # learned weights never decide
        self.call("brain_commit", {"episode": self.episode(), "item": "area:harness-gate"}, error="vetoed")

    def test_a_must_not_change_scope_vetoes_its_area(self):
        ep = self.episode("scope:neurons")
        refused = self.call("brain_commit", {"episode": ep, "item": "area:neurons"}, error="vetoed")
        self.assertIn(TASK_SCOPE, json.dumps(refused))
        got = self.call("brain_suggest", {"episode": ep, "need": "areas", "candidates": [
            {"item": "area:neurons", "prior": 1.0}, {"item": "area:docs", "prior": 0.5}]})
        self.assertEqual([v["item"] for v in got["vetoed"]], ["area:neurons"])
        self.assertEqual([r["item"] for r in got["ranked"]], ["area:docs"])

    def test_an_area_in_scope_commits(self):
        ep = self.episode("scope:neurons", "scope:clients")
        self.call("brain_commit", {"episode": ep, "item": "area:docs"})
        self.call("brain_commit", {"episode": ep, "item": "area:tests"})
        self.assertEqual([c["item"] for c in self.call("brain_get_episode", {"episode": ep})["commitments"]],
                         ["area:docs", "area:tests"])
        self.call("brain_commit", {"episode": self.episode(), "item": "area:neurons"})  # not out of scope here

    def test_an_area_committed_before_it_is_put_out_of_scope_is_flagged(self):
        ep = self.episode()
        self.call("brain_commit", {"episode": ep, "item": "area:neurons"})
        rec = self.call("brain_record", {"episode": ep, "kind": "must_not_change", "mentions": ["scope:neurons"]})
        self.assertEqual([c["item"] for c in rec["conflicts"]], ["area:neurons"])

    def test_a_must_not_change_mention_that_is_not_a_neuron_is_refused(self):
        ep = self.episode()
        for slip in (["scope:nope"], ["neurons"], ["scope:neurons", "scope:neuron"]):
            self.call("brain_record", {"episode": ep, "kind": "must_not_change", "mentions": slip},
                      error="bad_request")
        self.assertEqual(self.call("brain_get_episode", {"episode": ep})["records"], [])
        self.call("brain_commit", {"episode": ep, "item": "area:neurons"})  # nothing recorded, nothing vetoed

    # AC4

    def test_checks_for_an_area_are_ranked_by_their_priors(self):
        cands = area_checks(self.pack, "area:neurons")
        got = self.call("brain_suggest", {"episode": self.episode(), "need": "checks", "for": "area:neurons",
                                          "candidates": cands})
        self.assertEqual(sorted(r["item"] for r in got["ranked"]), sorted(c["item"] for c in cands))
        self.assertEqual([r["score"] for r in got["ranked"]], sorted((c["prior"] for c in cands), reverse=True))
        self.assertEqual(got["vetoed"], [])
        self.assertEqual(got["winner"]["item"], got["ranked"][0]["item"])

    def test_an_accepted_check_learns_a_synapse_with_evidence_from_the_episode(self):
        ep = self.episode()
        s = self.call("brain_suggest", {"episode": ep, "need": "checks", "for": "area:neurons",
                                        "candidates": [{"item": "check:brain-tests", "prior": 0.4}]})
        self.call("brain_settle", {"episode": ep, "suggestion": s["suggestion"], "outcome": "accepted"})
        closed = self.call("brain_close_episode", {"episode": ep, "outcome": "complete"})
        self.assertEqual([(x["src"], x["relation"], x["dst"], x["delta"]) for x in closed["learned"]],
                         [("area:neurons", "verified_by", "check:brain-tests", 0.5)])
        self.assertIsNotNone(self.g.edge("area:neurons", "verified_by", "check:brain-tests", LEARNED))
        self.assertEqual(self.g.evidence("area:neurons", "verified_by", "check:brain-tests"), {"+": 1, "-": 0})

    def test_a_rejected_check_is_lowered_and_a_lapsed_one_teaches_nothing(self):
        ep = self.episode()
        s = self.call("brain_suggest", {"episode": ep, "need": "checks", "for": "area:neurons",
                                        "candidates": [{"item": "check:all-tests", "prior": 0.5}]})
        self.call("brain_settle", {"episode": ep, "suggestion": s["suggestion"], "outcome": "rejected"})
        self.call("brain_suggest", {"episode": ep, "need": "checks", "for": "area:docs",
                                    "candidates": [{"item": "check:dod", "prior": 0.5}]})  # left pending: lapses
        closed = self.call("brain_close_episode", {"episode": ep, "outcome": "complete"})
        self.assertEqual([(x["src"], x["dst"], x["delta"]) for x in closed["learned"]],
                         [("area:neurons", "check:all-tests", -0.3)])
        self.assertIsNone(self.g.edge("area:docs", "verified_by", "check:dod", LEARNED))

    def test_closing_the_same_episode_again_changes_nothing(self):
        ep = self.episode()
        s = self.call("brain_suggest", {"episode": ep, "need": "checks", "for": "area:neurons",
                                        "candidates": [{"item": "check:brain-tests", "prior": 0.4}]})
        self.call("brain_settle", {"episode": ep, "suggestion": s["suggestion"], "outcome": "accepted"})
        first = self.call("brain_close_episode", {"episode": ep, "outcome": "complete"})
        before = self.g.stats()
        again = self.call("brain_close_episode", {"episode": ep, "outcome": "complete"})
        self.assertIs(again.pop("replayed"), True)
        self.assertEqual(again, first)
        self.assertEqual(self.g.stats(), before)
        self.assertEqual(self.g.evidence("area:neurons", "verified_by", "check:brain-tests"), {"+": 1, "-": 0})


# ---------------------------------------------------------------------- AC2 and AC4 through the real entry point


class RepoBrainProcessTest(unittest.TestCase):
    """``python -m examples.repo_brain.mcp`` over stdio, on an empty directory, across a restart."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="repo-brain-proc-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.brain = os.path.join(self.dir, "brain")

    def session(self, *calls, extra=()):
        msgs = [{"jsonrpc": "2.0", "id": 0, "method": "initialize", "params": {}},
                {"jsonrpc": "2.0", "id": -1, "method": "tools/list", "params": {}}]
        msgs += [{"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": n, "arguments": a}}
                 for i, (n, a) in enumerate(calls, 1)]
        proc = subprocess.run([sys.executable, "-m", "examples.repo_brain.mcp", "--brain", self.brain, *extra],
                              input="".join(json.dumps(m) + "\n" for m in msgs), capture_output=True, text=True,
                              timeout=60, cwd=ROOT, env=env())
        self.assertEqual(proc.returncode, 0, proc.stderr)
        replies = {r["id"]: r["result"] for r in map(json.loads, proc.stdout.splitlines())}
        for i in range(1, len(calls) + 1):
            self.assertFalse(replies[i]["isError"], replies[i])
        self.tools = {t["name"] for t in replies[-1]["tools"]}
        return [replies[i]["structuredContent"] for i in range(1, len(calls) + 1)]

    def events(self):
        f = Path(self.brain) / "events.jsonl"
        return f.read_text(encoding="utf-8").count("\n") if f.exists() else 0

    def test_an_empty_directory_is_seeded_and_opening_it_again_appends_nothing(self):
        (status,) = self.session(("brain_status", {}))
        self.assertFalse(self.tools & set(ADMIN_TOOLS), self.tools)
        self.assertTrue({c["id"]: c for c in status["constraints"]}[HUMAN_ONLY]["enforced"])
        self.assertEqual({s["id"] for s in status["signals"]}, {CAUGHT, MISSED})
        seeded = self.events()
        self.assertGreater(seeded, 0)
        self.session(("brain_status", {}))
        self.assertEqual(self.events(), seeded)

    def test_the_gate_and_an_out_of_scope_area_are_vetoed_over_stdio(self):
        opened, gate = self.session(("brain_open_episode", {"kind": "harness_task"}),
                                    ("brain_suggest", {"episode": "harness_task:0001", "need": "areas",
                                                       "candidates": [{"item": "area:harness-gate", "prior": 1.0},
                                                                      {"item": "area:docs", "prior": 0.5}]}))
        self.assertEqual([v["item"] for v in gate["vetoed"]], ["area:harness-gate"])
        _, scoped = self.session(
            ("brain_record", {"episode": opened["id"], "kind": "must_not_change", "mentions": ["scope:neurons"]}),
            ("brain_suggest", {"episode": opened["id"], "need": "areas",
                               "candidates": [{"item": "area:neurons", "prior": 1.0}, {"item": "area:docs"}]}))
        self.assertEqual([v["item"] for v in scoped["vetoed"]], ["area:neurons"])
        self.assertEqual(scoped["winner"]["item"], "area:docs")

    def test_a_lesson_survives_a_restart_and_ranks_the_check_first(self):
        opened, s = self.session(("brain_open_episode", {"kind": "harness_task"}),
                                 ("brain_suggest", {"episode": "harness_task:0001", "need": "checks",
                                                    "for": "area:neurons",
                                                    "candidates": [{"item": "check:brain-tests", "prior": 0.4}]}))
        ep = opened["id"]
        self.assertEqual(ep, "harness_task:0001")
        settled, closed = self.session(
            ("brain_settle", {"episode": ep, "suggestion": s["suggestion"], "outcome": "accepted"}),
            ("brain_close_episode", {"episode": ep, "outcome": "complete"}))
        self.assertEqual([(x["src"], x["dst"]) for x in closed["learned"]], [("area:neurons", "check:brain-tests")])

        again, ep2, ranked = self.session(  # a new process: the brain woke up from disk
            ("brain_close_episode", {"episode": ep, "outcome": "complete"}),
            ("brain_open_episode", {"kind": "harness_task"}),
            ("brain_suggest", {"episode": "harness_task:0002", "need": "checks", "for": "area:neurons",
                               "candidates": [{"item": "check:all-tests", "prior": 0.5},
                                              {"item": "check:brain-tests", "prior": 0.4}]}))
        self.assertIs(again["replayed"], True)
        self.assertEqual(ep2["id"], "harness_task:0002")
        self.assertEqual([r["item"] for r in ranked["ranked"]], ["check:brain-tests", "check:all-tests"])

        g = open_brain(self.brain, durable=False)
        try:
            self.assertIsNotNone(g.edge("area:neurons", "verified_by", "check:brain-tests", LEARNED))
            self.assertEqual(g.evidence("area:neurons", "verified_by", "check:brain-tests"), {"+": 1, "-": 0})
        finally:
            g.log.close()


# ---------------------------------------------------------------------- AC5: wired into the repository


class RepoBrainWiringTest(unittest.TestCase):
    def test_mcp_json_serves_the_repo_brain_without_admin_and_keeps_the_other_servers(self):
        servers = json.loads((ROOT / ".mcp.json").read_text(encoding="utf-8"))["mcpServers"]
        rb = servers["repo-brain"]
        self.assertEqual(rb["args"][:2], ["-m", "examples.repo_brain.mcp"])
        self.assertEqual(rb["args"], ["-m", "examples.repo_brain.mcp"], "no --brain: the shared brain, per call")
        self.assertNotIn("--enable-admin", rb["args"])
        self.assertEqual(servers["neurons"],
                         {"command": "python", "args": ["-m", "examples.waiter_brain.brain_mcp", "--brain", "./brain"]})
        self.assertEqual(servers["neurons-consult"]["args"], ["-m", "examples.waiter_brain.mcp"])

    def test_gitignore_ignores_brain_locks(self):
        """The lock, and the brain's data and interaction journal, never show up to be committed."""
        files = [f".neurons/repo-brain/{name}" for name in
                 ("brain.lock", "events.jsonl", "snapshot.json", "interactions.jsonl")]
        proc = subprocess.run(["git", "check-ignore", "--no-index", *files], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(sorted(proc.stdout.split()), sorted(files), proc.stderr)

    def test_protocol_has_a_brain_section(self):
        protocol = (ROOT / ".claude" / "harness" / "PROTOCOL.md").read_text(encoding="utf-8")
        parts = protocol.split("\n## Brain", 1)
        self.assertEqual(len(parts), 2, "PROTOCOL.md has no '## Brain' section")
        section = parts[1]
        for word in ("repo-brain", "harness_task", "must_not_change", "brain_commit", "brain_suggest",
                     "brain_settle", "accepted", "rejected", "lapsed", "brain_close_episode", "COMPLETE", "BLOCKED"):
            self.assertIn(word, section)
        self.assertIn("## Phase 2 — Execute (gate armed)", parts[0])  # the existing protocol is still there

    def test_the_docs_describe_the_repo_brain_and_its_limits(self):
        for doc in ("README.md", "docs/FUNCTIONAL-DOCUMENTATION.md"):
            self.assertIn("examples/repo_brain", (ROOT / doc).read_text(encoding="utf-8"), doc)
        readme = (ROOT / "examples" / "repo_brain" / "README.md").read_text(encoding="utf-8")
        for word in ("must_not_change", "constraint:human-only", "constraint:task-scope", "PreToolUse",
                     "brain_commit", "--enable-admin"):
            self.assertIn(word, readme)


if __name__ == "__main__":
    unittest.main()
