import unittest

from mini_claude.exercises import load_exercise
from mini_claude.runner import run_candidate


class RunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_tests_gate_good_and_bad_proposals(self):
        exercise = load_exercise("cart")
        starting_source = (exercise.project / "solution.py").read_text()
        bad = await run_candidate(exercise, "def cart_total(items):\n    return 0", use_docker=False)
        self.assertFalse(bad.passed)
        self.assertIn("FAIL", bad.output)

        good = await run_candidate(
            exercise,
            'def cart_total(items):\n    return sum(i["price_cents"] * i["quantity"] for i in items)',
            use_docker=False,
        )
        self.assertTrue(good.passed, good.output)
        self.assertIn("--- a/solution.py", good.diff)
        self.assertEqual((exercise.project / "solution.py").read_text(), starting_source)

    async def test_syntax_error_is_reported_without_execution(self):
        result = await run_candidate(load_exercise("cart"), "def invalid(:", use_docker=False)
        self.assertFalse(result.passed)
        self.assertIn("Syntax error", result.output)
