"""Run a read-only MCP server for one bundled exercise over stdio."""

import argparse
from dataclasses import asdict
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from .exercises import Exercise, exercise_names, load_exercise
from .model import DEMO_FIRST_ATTEMPTS, DEMO_SOLUTIONS
from .retrieval import search_docs as rank_documents
from .runner import TestResult, run_candidate


def make_server(
    exercise: Exercise, docs_dir: Path | None = None, verification: str | None = None,
) -> FastMCP:
    server = FastMCP("mini-claude-exercise", log_level="WARNING")
    files = {
        path.relative_to(exercise.root).as_posix(): path
        for folder, pattern in (("project", "*.py"), ("docs", "*.md"))
        for path in (exercise.root / folder).glob(pattern)
    }

    @server.tool()
    def list_files() -> dict[str, list[str]]:
        """List readable file paths for this exercise."""
        return {"paths": sorted(files)}

    @server.tool()
    def read_file(path: str) -> dict[str, str]:
        """Read a listed exercise file. Use a path returned by list_files."""
        if path not in files:
            raise ValueError("Choose a path from list_files.")
        return {"path": path, "text": files[path].read_text(encoding="utf-8")}

    @server.tool()
    def search_docs(query: str) -> dict[str, list[dict[str, str | int | float | None]]]:
        """Retrieve up to two relevant documentation passages with source paths."""
        return {"documents": rank_documents(exercise, query, index_dir=Path(".mini-claude"), docs_dir=docs_dir)}

    if verification:
        @server.tool()
        async def verify_candidate(source: str) -> dict[str, str | bool]:
            """Run the exercise's fixed test command against the proposed solution."""
            if verification == "scripted" and source not in (
                DEMO_FIRST_ATTEMPTS[exercise.name], DEMO_SOLUTIONS[exercise.name],
            ):
                return asdict(TestResult(False, "Offline verification accepts the bundled demo candidates.", ""))
            return asdict(await run_candidate(exercise, source, use_docker=verification == "docker"))

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exercise", choices=exercise_names())
    parser.add_argument("--docs-dir", type=Path)
    parser.add_argument("--verification", choices=("scripted", "docker"))
    args = parser.parse_args()
    make_server(load_exercise(args.exercise), args.docs_dir, args.verification).run(transport="stdio")


if __name__ == "__main__":
    main()
