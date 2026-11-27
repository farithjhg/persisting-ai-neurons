"""evals/learning.py runs the real brain and its conclusions hold: learning from misses beats the priors and gets near
the oracle; learning from catches alone does not move off the priors."""

import unittest

from evals import learning


class LearningEvalTest(unittest.TestCase):
    def test_the_conclusions(self):
        result = learning.evaluate(episodes=240, seeds=6)
        priors, oracle = result["priors"]["mean"], result["oracle"]
        told_misses = result["brain_by_review"]["1.0"]["mean"]
        catches_only = result["brain_by_review"]["0.0"]["mean"]
        self.assertGreater(told_misses, priors + 0.15)
        self.assertGreater(told_misses, oracle - 0.08)
        self.assertGreater(result["brain_cross_check"]["mean"], priors + 0.10)
        self.assertAlmostEqual(catches_only, priors, delta=0.03)


if __name__ == "__main__":
    unittest.main()
