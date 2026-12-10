"""Propose bounded Python changes and verify them against a pinned repository."""

import difflib
import re
from dataclasses import dataclass, replace
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from .model import Backend, ModelError, OpenAIBackend, Turn
from .repository import SourceFile, snapshot_sources
from .runner import MAX_SOURCE_BYTES, TestResult, run_in_docker
from .tools import repository_tools
from .workflow import Attempt, MAX_ATTEMPTS, Roles, Run, SYSTEM_PROMPTS, require_text

STRATEGIES = ("single", "plan", "multi")
DEFAULT_BUDGET = 6000
PUBLIC_TESTS = ("-m", "unittest", "discover", "-s", "tests", "-v")
REPOSITORY_PROMPTS = {
    **SYSTEM_PROMPTS,
    "planner": (
        'Find the affected code and project requirements with search_docs. Return JSON with a '
        'concise "plan" describing the fix, candidate files, and behavior to verify.'
    ),
    "implementer": (
        'Use the plan and tools to implement the issue. Return JSON with a "changes" object '
        'mapping up to four existing, editable Python paths to their complete new source. Read each '
        'file before replacing it and preserve unrelated functions. Use any test and reviewer feedback.'
    ),
    "single": (
        'Investigate and implement the issue. Use search_docs and read each file before replacing it. '
        'Return JSON with a "changes" object mapping up to four existing, editable Python paths '
        'to their complete new source. Preserve unrelated functions and use any test feedback.'
    ),
}


@dataclass
class BudgetedBackend:
    backend: OpenAIBackend
    remaining: int

    async def complete(self, role: str, messages: list[dict], tools: list[dict]) -> Turn:
        if self.remaining <= 0:
            raise ModelError("Completion token budget exhausted.")
        capped = replace(self.backend, max_completion_tokens=min(self.remaining, 3000))
        turn = await capped.complete(role, messages, tools)
        self.remaining -= turn.usage.get("completion_tokens", capped.max_completion_tokens)
        return turn


def validate_changes(files: list[SourceFile], changes: object) -> dict[str, str]:
    if not isinstance(changes, dict) or not 1 <= len(changes) <= 4:
        raise ValueError("Propose one to four existing editable Python files.")
    originals = {file.path: file.text for file in files if file.editable}
    cleaned = {}
    for path, source in changes.items():
        if path not in originals:
            raise ValueError("The candidate can only edit existing production Python files.")
        if not isinstance(source, str) or not source.strip() or len(source.encode()) > MAX_SOURCE_BYTES:
            raise ValueError("Each candidate file needs nonempty source under 12 KB.")
        if not source.endswith("\n"):
            source += "\n"
        try:
            compile(source, path, "exec")
        except (SyntaxError, ValueError) as exc:
            raise ValueError(f"Invalid Python source in {path}: {exc}") from exc
        if source != originals[path]:
            cleaned[path] = source
    if not cleaned:
        raise ValueError("Candidate is unchanged.")
    return cleaned


def make_diff(files: list[SourceFile], changes: dict[str, str]) -> str:
    originals = {file.path: file.text for file in files}
    return "".join(
        "".join(difflib.unified_diff(
            originals[path].splitlines(keepends=True), changes[path].splitlines(keepends=True),
            fromfile=f"a/{path}", tofile=f"b/{path}",
        ))
        for path in sorted(changes)
    )


async def verify_snapshot(
    files: list[SourceFile], changes: dict[str, str], *, hidden_tests: dict[str, str] | None = None,
) -> TestResult:
    diff = make_diff(files, changes)
    with TemporaryDirectory(prefix="mini-claude-repo-") as temporary:
        root = Path(temporary) / "project"
        for file in files:
            target = root / file.path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(changes.get(file.path, file.text).encode())
        for path, source in (hidden_tests or {}).items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(source, encoding="utf-8")
        args = ("-m", "unittest", "discover", "-s", "hidden_tests", "-v") if hidden_tests else PUBLIC_TESTS
        result = await run_in_docker(root, diff, args)
        if result.passed and not re.search(r"\bRan [1-9][0-9]* tests?\b", result.output):
            return TestResult(False, "The test command did not discover any tests.", diff)
        return result


async def run_issue(
    root: Path, commit: str, task: str, name: str, backend: Backend, *,
    strategy: str = "multi", budget: int = DEFAULT_BUDGET,
) -> tuple[Run, dict[str, str]]:
    if strategy not in STRATEGIES:
        raise ValueError("Unknown strategy.")
    started = perf_counter()
    run = Run(name, strategy)
    files = snapshot_sources(root)
    if isinstance(backend, OpenAIBackend):
        backend = BudgetedBackend(backend, budget)
    approved = {}
    context = {"task": task, "base_commit": commit}
    async with repository_tools(root, commit) as session:
        roles = Roles(backend, session, run, REPOSITORY_PROMPTS)
        await roles.discover_tools()
        try:
            if strategy != "single":
                run.plan = require_text(await roles.ask("planner", context), "plan")
            previous = {}
            for attempt in range(1, MAX_ATTEMPTS + 1):
                proposal = await roles.ask("single" if strategy == "single" else "implementer", {
                    **context, "plan": run.plan, "attempt": attempt, **previous,
                    "retrieved_passages": run.retrieved_documents,
                })
                try:
                    changes = validate_changes(files, proposal.get("changes"))
                except ValueError as exc:
                    changes = {}
                    test = TestResult(False, str(exc), "")
                else:
                    test = await verify_snapshot(files, changes)
                current = Attempt(test, "approve" if test.passed else "revise", test.output)
                run.attempts.append(current)
                run.events.append({"type": "verification", "attempt": attempt, "passed": test.passed})
                if strategy == "multi":
                    review = await roles.ask("reviewer", {
                        **context, "plan": run.plan, "tests_passed": test.passed,
                        "test_output": test.output, "diff": test.diff,
                        "retrieved_passages": run.retrieved_documents,
                    }, tool_access=False)
                    current.verdict = require_text(review, "verdict").strip().lower()
                    current.feedback = require_text(review, "feedback")
                    if current.verdict not in ("approve", "revise"):
                        raise ModelError("Reviewer verdict must be approve or revise.")
                if test.passed and current.verdict == "approve":
                    run.accepted = True
                    approved = changes
                    break
                previous = {"previous_changes": changes, "test_output": test.output, "review_feedback": current.feedback}
        except ModelError as exc:
            run.error = str(exc)
    run.elapsed_seconds = perf_counter() - started
    return run, approved
