import json
import unittest
from subprocess import CompletedProcess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import AsyncMock, patch

import httpx

from mini_claude.github_issue import command, fetch_issue, issue_identity, publish_approved
from mini_claude.issue_runner import make_diff, run_issue, validate_changes
from mini_claude.model import Turn
from mini_claude.repository import SourceFile
from mini_claude.runner import TestResult
from mini_claude.traces import load_trace, save_trace


class Script:
    async def complete(self, role, messages, tools):
        reply = {
            "planner": {"plan": "Correct the total calculation."},
            "implementer": {"changes": {"solution.py": "def total():\n    return 2\n"}},
            "reviewer": {"verdict": "approve", "feedback": "The proposed total matches the requirement."},
        }[role]
        return Turn({"content": json.dumps(reply)})


class IssueTests(unittest.IsolatedAsyncioTestCase):
    async def test_reviewed_patch_is_saved_against_its_snapshot(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "solution.py").write_text("def total():\n    return 1\n")
            verifier = AsyncMock(return_value=TestResult(True, "Ran 1 test\n\nOK", "diff"))
            with patch("mini_claude.issue_runner.verify_snapshot", verifier):
                run, changes = await run_issue(root, "abc", "Return 2", "Totals issue", Script())
            self.assertTrue(run.accepted)
            record = save_trace(run, directory=root / "traces")
            self.assertTrue(load_trace(record["id"], root / "traces")["run"]["accepted"])
            self.assertIn("return 2", changes["solution.py"])
            self.assertIn("return 1", (root / "solution.py").read_text())

    async def test_read_issue_and_default_branch(self):
        def respond(request):
            if request.url.path.endswith("/issues/14"):
                return httpx.Response(200, json={"title": "Use integer totals", "body": "Reproduction"})
            return httpx.Response(200, json={"default_branch": "main"})

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            issue = await fetch_issue("https://github.com/owner/repo/issues/14", client)
        self.assertEqual((issue.repository, issue.number, issue.branch), ("owner/repo", 14, "main"))

    def test_invalid_issue_url_and_unapproved_publish(self):
        with self.assertRaises(ValueError):
            issue_identity("https://github.com.example.com/owner/repo/issues/14")
        with self.assertRaises(ValueError):
            publish_approved({"subject": {}, "run": {"accepted": False}, "id": "0" * 32})

    def test_publish_rejects_a_moved_base_before_any_write(self):
        trace = {
            "id": "a" * 32,
            "subject": {
                "kind": "github_issue", "base_commit": "b" * 40, "branch": "main",
                "url": "https://github.com/owner/repo/issues/14", "title": "Adjust total", "body": "",
            },
            "run": {"accepted": True, "attempts": [{"test": {"passed": True}}]},
        }
        with patch("mini_claude.github_issue.command") as shell, patch(
            "mini_claude.github_issue.checkout", return_value="c" * 40,
        ):
            shell.return_value.stdout = "[]"
            with self.assertRaisesRegex(ValueError, "base branch has moved"):
                publish_approved(trace)
        self.assertEqual(shell.call_count, 1)
        self.assertEqual(shell.call_args.args[0][:3], ["gh", "pr", "list"])

    def test_publish_resumes_after_a_branch_push(self):
        with TemporaryDirectory() as directory:
            origin = Path(directory)
            old, new = "total = 1\n", "total = 2\n"
            command(["git", "init", "-b", "main"], origin)
            self.configure_git(origin)
            (origin / "solution.py").write_text(old)
            command(["git", "add", "solution.py"], origin)
            command(["git", "commit", "-m", "Initialize fixture"], origin)
            base = command(["git", "rev-parse", "HEAD"], origin).stdout.strip()
            trace = {
                "id": "a" * 32,
                "subject": {
                    "kind": "github_issue", "base_commit": base, "branch": "main",
                    "url": "https://github.com/owner/repo/issues/14", "title": "Adjust total", "body": "",
                    "changes": {"solution.py": new},
                },
                "run": {"accepted": True, "attempts": [{"test": {
                    "passed": True,
                    "diff": make_diff([SourceFile("solution.py", old)], {"solution.py": new}),
                }}]},
            }

            def local_checkout(issue, root):
                command(["git", "init"], root)
                self.configure_git(root)
                command(["git", "remote", "add", "origin", str(origin)], root)
                command(["git", "fetch", "--depth=1", "origin", "main"], root)
                command(["git", "checkout", "--detach", "FETCH_HEAD"], root)
                return base

            create_attempts = 0
            pushes = 0

            def fake_github(args, root, **kwargs):
                nonlocal create_attempts, pushes
                if args[:3] == ["gh", "pr", "list"]:
                    return CompletedProcess(args, 0, "[]", "")
                if args[:3] == ["gh", "pr", "create"]:
                    create_attempts += 1
                    if create_attempts == 1:
                        raise ValueError("Temporary GitHub error")
                    return CompletedProcess(args, 0, "https://github.com/owner/repo/pull/15", "")
                if args[:2] == ["git", "push"]:
                    pushes += 1
                return command(args, root, **kwargs)

            with patch("mini_claude.github_issue.checkout", local_checkout), patch(
                "mini_claude.github_issue.command", fake_github,
            ):
                with self.assertRaisesRegex(ValueError, "Temporary GitHub error"):
                    publish_approved(trace)
                self.assertTrue(publish_approved(trace).endswith("/pull/15"))
            self.assertEqual(pushes, 1)

    @staticmethod
    def configure_git(root):
        command(["git", "config", "user.name", "Fixture"], root)
        command(["git", "config", "user.email", "fixture@example.test"], root)

    def test_agent_cannot_replace_tests_or_write_unlisted_files(self):
        files = [SourceFile("solution.py", "x = 1\n"), SourceFile("tests/test.py", "")]
        for path in ("tests/test.py", "../outside.py", "new.py"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                validate_changes(files, {path: "x = 2"})
