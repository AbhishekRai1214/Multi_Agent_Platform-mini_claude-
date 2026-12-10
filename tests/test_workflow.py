import unittest
from unittest.mock import AsyncMock, patch

from mini_claude.exercises import load_exercise
from mini_claude.model import ScriptedBackend, Turn
from mini_claude.runner import TestResult
from mini_claude.workflow import MAX_ATTEMPTS, run_workflow


class WorkflowTests(unittest.IsolatedAsyncioTestCase):
    async def test_demo_revises_first_proposal_with_real_tools_and_tests(self):
        result = await run_workflow(load_exercise("cart"), ScriptedBackend())
        self.assertTrue(result.accepted)
        self.assertEqual([attempt.test.passed for attempt in result.attempts], [False, True])
        self.assertEqual([attempt.verdict for attempt in result.attempts], ["revise", "approve"])
        self.assertEqual(result.retrieved_paths[0], "docs/cart-policy.pdf")
        self.assertIn("read_file", result.tool_calls)
        self.assertEqual(result.tool_calls.count("verify_candidate"), 2)

    async def test_failing_tests_prevent_acceptance_and_retry_count_is_bounded(self):
        class AlwaysApproves(ScriptedBackend):
            async def complete(self, role, messages, tools):
                if role == "reviewer":
                    return Turn({"content": '{"verdict": "approve", "feedback": "OK"}'})
                return await super().complete(role, messages, tools)

        fail = AsyncMock(return_value=TestResult(False, "tests failed", ""))
        with patch("mini_claude.workflow.Roles.verify", fail):
            result = await run_workflow(load_exercise("cart"), AlwaysApproves())
        self.assertFalse(result.accepted)
        self.assertEqual(fail.await_count, MAX_ATTEMPTS)
