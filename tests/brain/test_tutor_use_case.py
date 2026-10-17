"""A second use case on the same brain: the study tutor of docs/BRAIN_INDEPENDENCE.md ("A second use case").

The tutor below is written against the ``neurons`` package only; it imports nothing from the waiter. It shows that
the brain's guarantees carry over unchanged to an unrelated domain: facts stay authoritative, a use-case constraint
beats anything learned, learning follows outcomes, unused experience fades, long-term memory survives a quiet period,
and everything survives restarts, compaction and cold storage, with personal data masked before it is stored.
"""

import shutil
import tempfile
import unittest

from neurons import EPISODIC, FACT, LEARNED, ColdStorage, ProtectedError, compact, mask, open_brain

from brain.fakes import DAY, Clock

SOLVED = 0.5   # the student solved the exercise after this explanation
WRONG = -0.3   # still wrong after it


class NotReady(Exception):
    """A concept whose prerequisites the student hasn't mastered can't be started."""


class Tutor:
    """A minimal study tutor: concepts with prerequisites, explanations for known misconceptions, sessions."""

    def __init__(self, g):
        self.g = g

    def seed(self):
        g = self.g
        g.add_node("course:fractions", "course", FACT, name="Fractions")
        g.add_node("concept:fractions", "concept", FACT, name="Fractions")
        g.add_node("concept:adding-fractions", "concept", FACT, name="Adding fractions")
        g.add_edge("concept:adding-fractions", "requires", "concept:fractions", FACT)
        g.add_node("misconception:add-denominators", "misconception", FACT, concept="concept:adding-fractions",
                   text="adds the denominators: 1/2 + 1/3 = 2/5")
        for eid, name, prior in (("explanation:pizza", "Pizza slices", 1.0),
                                 ("explanation:number-line", "Number line", 0.8)):
            g.add_node(eid, "explanation", FACT, name=name)
            g.add_edge(eid, "addresses", "misconception:add-denominators", FACT, weight=prior)
        return self

    # ------------------------------------------------------------- an episode

    def open_session(self, student):
        n = len(self.g.find(type="session")) + 1
        sid = f"session:{n:04d}"
        if self.g.node(f"student:{student}") is None:
            self.g.add_node(f"student:{student}", "student", FACT, mastered=["concept:fractions"])
        self.g.add_node(sid, "session", EPISODIC, status="open", student=f"student:{student}", turn=0)
        return sid

    def say(self, sid, text):
        turn = self.g.node(sid).props["turn"] + 1
        uid = f"{sid}:u{turn:03d}"
        self.g.add_node(uid, "utterance", EPISODIC, text=mask(text), turn=turn)
        self.g.add_edge(sid, "said", uid, EPISODIC)
        self.g.set_props(sid, turn=turn)

    def start(self, sid, concept):
        """Constraint (acting): never start a concept whose prerequisites the student hasn't mastered."""
        mastered = set(self.g.node(self.g.node(sid).props["student"]).props["mastered"])
        missing = [e.dst for e in self.g.out(concept, "requires", FACT) if e.dst not in mastered]
        if missing:
            raise NotReady(f"{concept} needs {missing}")
        self.g.add_edge(sid, "studies", concept, EPISODIC)

    def explain(self, sid, misconception):
        """Candidates from facts (not yet tried this session), scored by the curated prior plus what was learned."""
        tried = {self.g.node(e.dst).props["explanation"] for e in self.g.out(sid, "explained")}
        def score(e):
            return e.weight + self.g.effective_weight(misconception, "resolved_by", e.src)
        best = max((e for e in self.g.inn(misconception, "addresses", FACT) if e.src not in tried), key=score).src
        rid = f"{sid}:e{len(self.g.out(sid, 'explained')) + 1:02d}"
        self.g.add_node(rid, "explained", EPISODIC, explanation=best, misconception=misconception, outcome="pending")
        self.g.add_edge(sid, "explained", rid, EPISODIC)
        self.g.add_edge(rid, "used", best, EPISODIC)
        return best

    def result(self, sid, solved):
        last = self.g.out(sid, "explained")[-1].dst
        self.g.set_props(last, outcome="solved" if solved else "wrong")

    def close(self, sid):
        """Learning from outcomes, once; the student's summary is written as plain facts."""
        session = self.g.node(sid)
        for e in self.g.out(sid, "explained"):
            p = self.g.node(e.dst).props
            if p["outcome"] in ("solved", "wrong"):
                self.g.reinforce(p["misconception"], "resolved_by", p["explanation"],
                                 SOLVED if p["outcome"] == "solved" else WRONG)
        solved = [self.g.node(e.dst).props for e in self.g.out(sid, "explained")
                  if self.g.node(e.dst).props["outcome"] == "solved"]
        student = self.g.node(session.props["student"])
        mastered = set(student.props["mastered"]) | {self.g.node(p["misconception"]).props["concept"] for p in solved}
        self.g.set_props(student.id, mastered=sorted(mastered))
        self.g.set_props(sid, status="closed")

    def session(self, student, solved_with=None):
        """One study session on adding fractions: explanations until the student solves it (or gives up)."""
        sid = self.open_session(student)
        self.say(sid, "Hi, I'm stuck on adding fractions")
        self.start(sid, "concept:adding-fractions")
        for _ in range(2):
            used = self.explain(sid, "misconception:add-denominators")
            self.result(sid, solved=(used == solved_with))
            if used == solved_with:
                break
        self.close(sid)
        return sid


class TutorTestCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tutor-test-")
        self.clock = Clock()
        self.tutor = Tutor(open_brain(self.dir, clock=self.clock, durable=False)).seed()

    def tearDown(self):
        self.tutor.g.log.close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def restart(self):
        self.tutor.g.log.close()
        self.tutor = Tutor(open_brain(self.dir, clock=self.clock, durable=False))

    def weight(self, expl):
        return self.tutor.g.effective_weight("misconception:add-denominators", "resolved_by", expl)

    def first_explanation(self):
        sid = self.tutor.open_session("probe")
        return self.tutor.explain(sid, "misconception:add-denominators")


class TutorLearningTest(TutorTestCase):
    def test_a_new_tutor_follows_the_curated_prior(self):
        self.assertEqual(self.first_explanation(), "explanation:pizza")

    def test_students_outcomes_change_the_explanation_offered_first(self):
        for i in range(3):  # pizza doesn't work for them; the number line does
            self.tutor.session(f"s{i}", solved_with="explanation:number-line")
            self.clock.now += 3600
        self.assertLess(self.weight("explanation:pizza"), 0)
        self.assertGreater(self.weight("explanation:number-line"), 0)
        self.assertEqual(self.first_explanation(), "explanation:number-line")

    def test_learning_never_writes_facts(self):
        for i in range(5):
            self.tutor.session(f"s{i}", solved_with="explanation:number-line")
        g = self.tutor.g
        self.assertEqual(g.edge("explanation:pizza", "addresses", "misconception:add-denominators", FACT).weight, 1.0)
        self.assertEqual({e.layer for e in g.out("misconception:add-denominators", "resolved_by")}, {LEARNED})

    def test_the_prerequisite_constraint_beats_what_was_learned(self):
        for i in range(5):
            self.tutor.session(f"s{i}", solved_with="explanation:number-line")
        g = self.tutor.g
        g.add_node("student:newcomer", "student", FACT, mastered=[])  # hasn't mastered fractions yet
        sid = g.add_node("session:9999", "session", EPISODIC, status="open", student="student:newcomer", turn=0).id
        with self.assertRaises(NotReady):
            self.tutor.start(sid, "concept:adding-fractions")

    def test_mastery_is_remembered_for_the_student(self):
        self.tutor.session("ana", solved_with="explanation:pizza")
        self.assertIn("concept:adding-fractions", self.tutor.g.node("student:ana").props["mastered"])


class TutorMemoryTest(TutorTestCase):
    def test_unused_experience_fades(self):
        self.tutor.session("s0", solved_with="explanation:number-line")
        before = self.weight("explanation:number-line")
        self.clock.now += 30 * DAY
        self.assertAlmostEqual(self.weight("explanation:number-line"), before / 2, places=6)

    def test_what_twenty_students_confirmed_survives_the_summer_break(self):
        for i in range(20):
            self.tutor.session(f"s{i}", solved_with="explanation:number-line")
            self.clock.now += 3600
        self.clock.now += 365 * DAY
        self.assertGreaterEqual(self.weight("explanation:number-line"), 0.5)
        self.assertEqual(self.first_explanation(), "explanation:number-line")

    def test_a_single_sessions_lesson_fades_over_the_break(self):
        self.tutor.session("s0", solved_with="explanation:number-line")
        self.clock.now += 365 * DAY
        self.assertLess(abs(self.weight("explanation:number-line")), 0.01)
        self.assertEqual(self.first_explanation(), "explanation:pizza")

    def test_restart_and_compaction_keep_everything(self):
        for i in range(3):
            self.tutor.session(f"s{i}", solved_with="explanation:number-line")
        before = (self.weight("explanation:number-line"), self.tutor.g.node("student:s0").props["mastered"])
        self.restart()
        compact(self.tutor.g, self.dir)
        self.restart()
        after = (self.weight("explanation:number-line"), self.tutor.g.node("student:s0").props["mastered"])
        self.assertEqual(before, after)
        self.assertEqual(self.first_explanation(), "explanation:number-line")

    def test_a_session_goes_to_cold_storage_and_comes_back_intact(self):
        sid = self.tutor.session("s0", solved_with="explanation:number-line")
        g, cold = self.tutor.g, ColdStorage(self.dir)
        ids = [sid] + [n for n in g.nodes if n.startswith(sid + ":")]
        snap = g.subgraph(ids)
        cold.put(sid, snap)
        g.archive(ids)
        self.assertIsNone(g.node(sid))
        self.assertGreater(self.weight("explanation:number-line"), 0)  # learning outlives the episode
        restored = cold.get(sid)
        g.restore(restored["nodes"], restored["edges"])
        self.assertEqual(g.node(sid).props["status"], "closed")
        self.assertEqual(len(g.out(sid, "explained")), 2)

    def test_an_explanation_used_in_a_session_can_only_be_retired(self):
        self.tutor.session("s0", solved_with="explanation:number-line")
        with self.assertRaises(ProtectedError):
            self.tutor.g.delete_node("explanation:number-line", cascade=True)

    def test_personal_data_is_masked_before_it_is_stored(self):
        sid = self.tutor.open_session("s0")
        self.tutor.say(sid, "email me at ana@example.com or call +34 612 345 678")
        text = self.tutor.g.node(f"{sid}:u001").props["text"]
        self.assertNotIn("ana@example.com", text)
        self.assertNotIn("612", text)
        self.assertIn("[email]", text)


if __name__ == "__main__":
    unittest.main()
