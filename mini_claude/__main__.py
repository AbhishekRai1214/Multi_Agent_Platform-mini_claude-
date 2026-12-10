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


async def issue_command(args, parser: argparse.ArgumentParser) -> int:
    from tempfile import TemporaryDirectory

    import httpx

    from .github_issue import checkout, fetch_issue, issue_subject
    from .issue_runner import run_issue
    from .repository import RepositoryIndex, snapshot_sources
    from .traces import save_trace

    backend = None if args.inspect else make_backend(parser, True, args.model)
    headers = {"Accept": "application/vnd.github+json"}
    if token := os.getenv("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {token}"
    try:
        async with httpx.AsyncClient(headers=headers, timeout=20) as client:
            issue = await fetch_issue(args.url, client)
    except httpx.RequestError as exc:
        raise ValueError("Could not reach GitHub.") from exc
    with TemporaryDirectory(prefix="mini-claude-issue-") as directory:
        root = Path(directory)
        commit = await asyncio.to_thread(checkout, issue, root)
        print(f"[Issue] {terminal_text(issue.title)}")
        print(f"[Base] {commit}")
        if args.inspect:
            passages = RepositoryIndex(snapshot_sources(root), commit).search(issue.task)
            for source in passages:
                print(terminal_text(f'{source["path"]}:{source["start_line"]}-{source["end_line"]}'))
            return 0
        run, changes = await run_issue(root, commit, issue.task, f"#{issue.number} {issue.title}", backend, strategy=args.strategy)
    print_run(run)
    trace = save_trace(run, subject=issue_subject(issue, commit, changes))
    print(f'[Trace] {trace["id"]}')
    return 0 if run.accepted else 1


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
    issue = commands.add_parser("issue", help="Prepare a verified patch for a GitHub issue")
    issue.add_argument("url")
    issue.add_argument("--inspect", action="store_true", help="Read the issue and search its pinned checkout")
    issue.add_argument("--strategy", choices=("single", "plan", "multi"), default="multi")
    issue.add_argument("--model", default=DEFAULT_MODEL)
    from .benchmark import case_ids

    bench = commands.add_parser("benchmark", help="Compare strategies on paired repository tasks")
    bench.add_argument("--live", action="store_true")
    bench.add_argument("--model", default=DEFAULT_MODEL)
    bench.add_argument("--case", action="append", choices=case_ids(), default=[])
    bench.add_argument("--output", type=Path)
    bench.add_argument("--trace-dir", type=Path, help="Save the benchmark runs for replay")
    bench.add_argument("--budget", type=int, default=6000, help="Completion token limit per live run")
    bench.add_argument("--prices", type=float, nargs=2, metavar=("INPUT", "OUTPUT"), help="USD per million tokens")
    publish = commands.add_parser("publish", help="Publish an approved issue trace as a draft PR")
    publish.add_argument("trace_id")
    publish.add_argument("--approve", action="store_true", help="Approve pushing the patch and opening a draft PR")
    args = parser.parse_args()

    if args.command == "issue":
        from .github_issue import issue_identity

        try:
            issue_identity(args.url)
            return asyncio.run(issue_command(args, parser))
        except (ValueError, OSError) as exc:
            parser.error(terminal_text(str(exc)))
    if args.command == "benchmark":
        import math

        from .benchmark import benchmark

        if args.budget < 1 or args.prices and not all(math.isfinite(rate) and rate >= 0 for rate in args.prices):
            parser.error("Use a positive token budget and finite, nonnegative prices.")
        backend = make_backend(parser, True, args.model) if args.live else None
        report = asyncio.run(benchmark(
            backend, selected_cases=tuple(args.case), budget=args.budget, prices=args.prices,
            trace_dir=args.trace_dir,
        ))
        output = json.dumps(report, indent=2) + "\n"
        if args.output:
            args.output.write_text(output, encoding="utf-8")
            print(f"Wrote {args.output}")
            for strategy, scores in report["summary"].items():
                print(f"{strategy}: {scores['hidden_passed']}/{scores['runs']} passed held-out tests")
        else:
            print(output, end="")
        return int(any(run["error"] for run in report["runs"]))
    if args.command == "publish":
        from .github_issue import publish_approved
        from .traces import load_trace

        if not args.approve:
            parser.error("Review the saved patch first, then pass --approve to publish it.")
        try:
            print(publish_approved(load_trace(args.trace_id)))
        except (ValueError, OSError) as exc:
            parser.error(terminal_text(str(exc)))
        return 0


    if args.command == "serve":
        import uvicorn

        from .traces import DEFAULT_TRACE_DIR
        from .web import create_app

        if args.enable_live and args.host not in ("localhost", "127.0.0.1"):
            parser.error("The live web app uses a loopback address.")
        live_backend = make_backend(parser, True, args.model) if args.enable_live else None
        trace_dir = DEFAULT_TRACE_DIR
        if args.host not in ("localhost", "127.0.0.1"):
            trace_dir = trace_dir / "preview"
        app = create_app(live_backend=live_backend, docs_dir=args.docs_dir, trace_dir=trace_dir)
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
    from .traces import save_trace

    print_run(run)
    trace = save_trace(run)
    print(f'[Trace] {trace["id"]}')
    return 0 if run.accepted else 1


if __name__ == "__main__":
    sys.exit(main())
