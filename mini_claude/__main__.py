"""Command line interface for demo and live coding runs."""

import argparse
import asyncio
import os
import subprocess
import sys

from .exercises import exercise_names, load_exercise
from .model import OpenAIBackend, ScriptedBackend
from .runner import IMAGE
from .workflow import Run, run_workflow

DEFAULT_MODEL = "gpt-4.1-mini"


def make_backend(parser: argparse.ArgumentParser, live: bool, model: str):
    if not live:
        return ScriptedBackend()
    key = os.getenv("OPENAI_API_KEY")
    if not key:
        parser.error("Live mode requires OPENAI_API_KEY.")
    try:
        check = subprocess.run(
            ["docker", "image", "inspect", IMAGE], capture_output=True, timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        parser.error("Live mode requires a running Docker installation.")
    if check.returncode:
        parser.error(f"Start Docker and run: docker pull {IMAGE}")
    return OpenAIBackend(key, model)


def terminal_text(text: str) -> str:
    return "".join(char for char in text if char.isprintable() or char in "\n\t")


def print_run(run: Run) -> None:
    if run.plan:
        print(f"[Planner] {terminal_text(run.plan)}")
    print("[MCP] " + (", ".join(run.tool_calls) or "No tool calls"))
    print("[Retrieval] " + (", ".join(run.retrieved_paths) or "No documents"))
    for number, attempt in enumerate(run.attempts, 1):
        print(f"\n[Tests, attempt {number}] {'passed' if attempt.test.passed else 'failed'}")
        print(terminal_text(attempt.test.output))
        if run.strategy == "multi":
            print(f"[Reviewer] {terminal_text(attempt.verdict)} — {terminal_text(attempt.feedback)}")
    if run.attempts and run.attempts[-1].test.diff:
        print("\n[Proposed diff]")
        print(terminal_text(run.attempts[-1].test.diff).rstrip())
    if run.error:
        print(f"\n[Error] {terminal_text(run.error)}")
    print(f"\n[Result] {'accepted' if run.accepted else 'stopped without acceptance'}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    for name, help_text in (("demo", "Use scripted model replies"), ("live", "Use OpenAI and Docker")):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("exercise", choices=exercise_names())
        command.add_argument("--strategy", choices=("multi", "single"), default="multi")
        if name == "live":
            command.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()
    backend = make_backend(parser, args.command == "live", getattr(args, "model", DEFAULT_MODEL))
    exercise = load_exercise(args.exercise)
    print(f"[Task] {exercise.task}")
    run = asyncio.run(run_workflow(exercise, backend, strategy=args.strategy))
    print_run(run)
    return 0 if run.accepted else 1


if __name__ == "__main__":
    sys.exit(main())
