"""Command line interface for demo and live coding runs."""

import argparse
import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path

from .evaluation import evaluate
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


def docs_directory(value: str) -> Path:
    path = Path(value).expanduser().resolve()
    if not path.is_dir():
        raise argparse.ArgumentTypeError("Choose an existing documentation directory.")
    return path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(required=True, dest="command")
    for name, help_text in (("demo", "Use scripted model replies"), ("live", "Use OpenAI and Docker")):
        command = commands.add_parser(name, help=help_text)
        command.add_argument("exercise", choices=exercise_names())
        command.add_argument("--docs-dir", type=docs_directory, help="Index local PDFs and Markdown from this directory")
        command.add_argument("--strategy", choices=("multi", "single"), default="multi")
        if name == "live":
            command.add_argument("--model", default=DEFAULT_MODEL)
    evaluation = commands.add_parser("eval", help="Compare multi-role and single-role runs")
    evaluation.add_argument("--live", action="store_true", help="Use OpenAI and Docker for all runs")
    evaluation.add_argument("--model", default=DEFAULT_MODEL)
    evaluation.add_argument("--output", type=Path, help="Write the JSON report to a file")
    serve = commands.add_parser("serve", help="Start the web app")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=3000)
    serve.add_argument("--enable-live", action="store_true", help="Enable OpenAI runs on the loopback interface")
    serve.add_argument("--model", default=DEFAULT_MODEL)
    serve.add_argument("--docs-dir", type=docs_directory, help="Index local PDFs and Markdown from this directory")
    args = parser.parse_args()

    if args.command == "serve":
        import uvicorn

        from .web import create_app

        if args.enable_live and args.host not in ("localhost", "127.0.0.1"):
            parser.error("The live web app uses a loopback address.")
        live_backend = make_backend(parser, True, args.model) if args.enable_live else None
        app = create_app(live_backend=live_backend, docs_dir=args.docs_dir)
        uvicorn.run(app, host=args.host, port=args.port)
        return 0

    live = args.command == "live" or (args.command == "eval" and args.live)
    backend = make_backend(parser, live, getattr(args, "model", DEFAULT_MODEL))

    if args.command == "eval":
        report = asyncio.run(evaluate(backend))
        rendered = json.dumps(report, indent=2) + "\n"
        if args.output:
            args.output.write_text(rendered, encoding="utf-8")
            print(f"Wrote {args.output}")
            for strategy, scores in report["summary"].items():
                print(f"{strategy}: {scores['accepted']}/{scores['runs']} accepted")
        else:
            print(rendered, end="")
        return int(any(run["error"] for run in report["runs"]))

    exercise = load_exercise(args.exercise)
    print(f"[Task] {exercise.task}")
    run = asyncio.run(run_workflow(exercise, backend, strategy=args.strategy, docs_dir=args.docs_dir))
    print_run(run)
    return 0 if run.accepted else 1


if __name__ == "__main__":
    sys.exit(main())
