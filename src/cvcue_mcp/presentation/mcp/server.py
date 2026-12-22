"""Turns a toolbox into an MCP server."""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from . import prompts
from .instructions import render_instructions
from .toolkit import Toolbox


def create_mcp(toolbox: Toolbox, *, note: str = "", **options: Any) -> FastMCP:
    """`note` is added to the instructions; the options are FastMCP's own."""
    mcp = FastMCP(name="cv-cue-mcp", instructions=render_instructions(toolbox) + note, tools=toolbox.tools, **options)
    prompts.register(mcp)
    return mcp
