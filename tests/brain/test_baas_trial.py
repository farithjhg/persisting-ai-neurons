"""Brain-as-a-Service trial harness: offline mechanics with a deterministic fake model (no network). Every trust
decision is the core's (`neurons.trust` through the server's /trust routes); the trial owns no policy."""

import inspect
import unittest

from examples.baas_trial import world
from examples.baas_trial import trial as trial_module
from examples.baas_trial.trial import FakeModel, Trial


class BaasTrialTest(unittest.TestCase):
    def run_trial(self, model, **options):
        trial = Trial(model, **options)
        try:
            setup = trial.upload()
            return setup, trial.run()
        finally:
            trial.close()

    def test_upload_counts_neurons_and_accepts_only_grounded_seed_claims(self):
        setup, _report = self.run_trial(FakeModel(), questions=1)
        keys, values = len(world.CATALOGUE), sum(len(v) for v in world.FIELDS.values())
        self.assertEqual(setup["fact_neurons"], keys + values + 1)
        self.assertEqual(setup["seed_claims_accepted_e1"], len(world.SEED_ROWS))
        self.assertEqual(setup["seed_claims_rejected"], 0)
        self.assertEqual(setup["seed_claims_dropped_by_trial"], 0)
        self.assertEqual(setup["trust_keys"], keys)

    def test_brain_takes_over_repeated_questions_without_trusting_a_wrong_model_answer(self):
        claims = world.claims()
        wrong = {claims[0], claims[1]}
        _setup, report = self.run_trial(FakeModel(wrong=wrong), questions=500, accept_rate=0.3, seed=3)
        brain = report["paths"].get("brain_trusted", {"answers": 0, "wrong": 0})
        self.assertGreater(brain["answers"], 0)
        self.assertEqual(brain["wrong"], 0)
        self.assertEqual(report["claims"]["wrong_ever_trusted"], 0)
        self.assertLess(report["totals"]["llm_calls"], report["totals"]["baseline_llm_calls"])
        self.assertEqual(sum(r["questions"] for r in report["weeks"]), report["questions_answered"])
        self.assertEqual({v["check"] for v in report["validation"]}.__len__(), 6)
        # The core decided every state and promotion, with no human review on the path.
        self.assertEqual(report["policy"], "trust/1")
        self.assertEqual(report["claims"]["state_counts"], report["trust_stats"]["claims"])
        self.assertEqual(sum(report["claims"]["state_counts"].values()), report["claims"]["total"])
        self.assertGreater(report["claims"]["promotions"], 0)
        self.assertEqual(report["claims"]["promotions_with_human_review"], 0)
        self.assertEqual(sum(report["trust_stats"]["promotions"].values()), report["claims"]["promotions"])
        # Independent evidence arrived only through its own credentials, and verified weight only in signed reports.
        by_credential = report["totals"]["evidence_by_credential"]
        self.assertGreater(by_credential.get("connector", 0), 0)
        self.assertGreater(by_credential.get("verifier", 0), 0)
        self.assertGreater(by_credential.get("reporter", 0), 0)

    def test_wrong_seed_extraction_is_refused_by_the_core(self):
        class WrongExtraction(FakeModel):
            def _complete(self, system, user, output_limit):
                text, usage = super()._complete(system, user, output_limit)
                if '"extract"' in user:
                    text = text.replace('"answer": "30"', '"answer": "300"', 1)
                return text, usage

        setup, _report = self.run_trial(WrongExtraction(), questions=1)
        self.assertEqual(setup["seed_claims_accepted_e1"], len(world.SEED_ROWS) - 1)
        self.assertEqual(setup["seed_claims_rejected"], 1)  # refused by the core, not dropped by the trial
        self.assertEqual(setup["seed_claims_dropped_by_trial"], 0)

    def test_a_seed_row_without_a_second_extraction_is_dropped_by_the_trial(self):
        class UnknownRow(FakeModel):
            def _complete(self, system, user, output_limit):
                text, usage = super()._complete(system, user, output_limit)
                if '"extract"' in user:
                    text = text.replace('"country": "ES", "category": "standard"', '"country": "PT", "category": "standard"', 1)
                return text, usage

        setup, _report = self.run_trial(UnknownRow(), questions=1)
        self.assertEqual(setup["seed_claims_dropped_by_trial"], 1)  # never reached the core
        self.assertEqual(setup["seed_claims_rejected"], 0)
        self.assertEqual(setup["seed_claims_accepted_e1"], len(world.SEED_ROWS) - 1)

    def test_the_trial_owns_no_trust_policy(self):
        source = inspect.getsource(trial_module)
        for private in ("def _evaluate", "def _transition", "def _mature", "class Claim", "/knowledge/publish"):
            self.assertNotIn(private, source)

    def test_budget_cap_stops_before_overspending(self):
        _setup, report = self.run_trial(FakeModel(max_calls=20), questions=200)
        self.assertLessEqual(report["totals"]["llm_calls"], 20)
        self.assertLess(report["questions_answered"], 200)


if __name__ == "__main__":
    unittest.main()
