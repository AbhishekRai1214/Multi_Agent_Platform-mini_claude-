"""Read-only MCP tools for a pinned repository snapshot."""

import argparse
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from .repository import RepositoryIndex, snapshot_sources


def make_server(index: RepositoryIndex) -> FastMCP:
    server = FastMCP("mini-claude-repository", log_level="WARNING")

    @server.tool()
    def list_files() -> dict[str, list[str]]:
        """List readable repository paths and the subset eligible for edits."""
        return {"paths": sorted(index.files), "editable": sorted(
            path for path, file in index.files.items() if file.editable
        )}

    @server.tool()
    def read_file(path: str, start_line: int = 1, end_line: int | None = None) -> dict[str, str | int]:
        """Read a line range from a repository path returned by list_files or search_docs."""
        if path not in index.files or start_line < 1 or end_line is not None and end_line < start_line:
            raise ValueError("Choose a listed path and a valid line range.")
        lines = index.files[path].text.splitlines()
        stop = min(len(lines), start_line + 159, end_line or len(lines))
        return {
            "path": path, "commit": index.commit, "start_line": start_line, "end_line": stop,
            "text": "\n".join(lines[start_line - 1:stop])[:10000],
        }

    @server.tool()
    def search_docs(query: str) -> dict[str, list[dict[str, str | int | float | bool | None]]]:
        """Search code symbols, tests, and docs. Returns commit and line citations."""
        return {"documents": index.search(query)}

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("commit")
    args = parser.parse_args()
    make_server(RepositoryIndex(snapshot_sources(args.root), args.commit)).run(transport="stdio")


if __name__ == "__main__":
    main()
