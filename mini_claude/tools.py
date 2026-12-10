"""Discover and call MCP tools through an exercise-scoped client session."""

import sys
from contextlib import asynccontextmanager
from datetime import timedelta

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


@asynccontextmanager
async def exercise_tools(name: str):
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "mini_claude.mcp_server", name],
    )
    async with stdio_client(server) as (read, write):
        async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=10)) as session:
            await session.initialize()
            yield session
