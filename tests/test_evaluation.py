import unittest

from mini_claude.evaluation import evaluate
from mini_claude.exercises import exercise_names
from mini_claude.model import ScriptedBackend


class EvaluationTests(unittest.IsolatedAsyncioTestCase):
    async def test_scripted_report_covers_every_task_with_both_strategies(self):
        report = await evaluate(ScriptedBackend())
        self.assertEqual(report["mode"], "scripted")
        self.assertEqual(
            {(run["exercise"], run["strategy"]) for run in report["runs"]},
            {(name, strategy) for name in exercise_names() for strategy in ("multi", "single")},
        )
        for run in report["runs"]:
            self.assertTrue(run["accepted"], run)
            self.assertTrue(run["final_tests_passed"], run)
            self.assertTrue(run["retrieval_hit"], run)
            self.assertEqual([attempt["tests_passed"] for attempt in run["attempts"]], [False, True])
