"""Discover and call MCP tools through an exercise-scoped client session."""

import sys
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


@asynccontextmanager
async def exercise_tools(
    name: str, docs_dir: Path | None = None, *, verification: str | None = None,
):
    args = ["-m", "mini_claude.mcp_server", name]
    if docs_dir is not None:
        args.extend(("--docs-dir", str(docs_dir)))
    if verification is not None:
        args.extend(("--verification", verification))
    async with open_tools(args) as session:
        yield session


@asynccontextmanager
async def repository_tools(root: Path, commit: str):
    async with open_tools(["-m", "mini_claude.repository_mcp", str(root), commit]) as session:
        yield session


@asynccontextmanager
async def open_tools(args: list[str]):
    server = StdioServerParameters(
        command=sys.executable,
        args=args,
    )
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=35)) as session:
            await session.initialize()
            yield session
