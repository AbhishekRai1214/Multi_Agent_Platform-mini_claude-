import os
import stat
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

from mini_claude.exercises import load_exercise
from mini_claude.runner import TestResult, run_candidate, run_in_docker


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

    @unittest.skipUnless(os.name == "posix", "POSIX file modes")
    async def test_docker_runner_makes_nested_snapshot_readable(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            tests = root / "tests"
            tests.mkdir(mode=0o700)
            test = tests / "test_example.py"
            test.write_text("")
            test.chmod(0o600)

            async def verify_modes(*args, **kwargs):
                self.assertEqual(stat.S_IMODE(tests.stat().st_mode), 0o755)
                self.assertEqual(stat.S_IMODE(test.stat().st_mode), 0o644)
                return TestResult(True, "", "")

            with patch("mini_claude.runner.run_tests", AsyncMock(side_effect=verify_modes)):
                await run_in_docker(root, "", ("-m", "unittest"))
