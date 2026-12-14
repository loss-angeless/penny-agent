"""MCP stdio client for the mock bank."""
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from penny.core.config import ROOT


@asynccontextmanager
async def connect_bank(bank_path: str | Path):
    """Start one local MCP server and keep its session open for the caller."""
    # Pass the selected bank database to this local server process.
    env = dict(os.environ)
    env["PENNY_BANK_DB_PATH"] = str(Path(bank_path).resolve())
    server = StdioServerParameters(
        command=sys.executable,
        args=["-m", "revoloot.server"],
        cwd=str(ROOT),
        env=env,
    )

    # The MCP subprocess needs a real file descriptor, even when the caller
    # captures Python's stderr with an in-memory stream.
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as errors:
        async with stdio_client(server, errlog=errors) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


async def call_bank(session, name: str, arguments: dict):
    """Return the structured MCP response or raise on a tool failure."""
    result = await session.call_tool(name, arguments)
    if result.isError:
        raise RuntimeError(f"MCP {name} failed: {result.content}")
    if result.structuredContent is not None:
        return result.structuredContent

    # Some SDK versions return dictionary results as one JSON text block.
    if len(result.content) == 1 and result.content[0].type == "text":
        try:
            value = json.loads(result.content[0].text)
        except (TypeError, ValueError) as exc:
            raise RuntimeError(f"MCP {name} returned invalid JSON") from exc
        if isinstance(value, dict):
            return value

    raise RuntimeError(f"MCP {name} returned no structured data")
