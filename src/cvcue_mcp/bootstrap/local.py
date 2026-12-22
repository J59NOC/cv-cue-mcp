"""
The local server (stdio, or HTTP for a single user): one CV-CUE client for the
process, using this machine's credentials.
"""

from __future__ import annotations

import logging
import os
import secrets
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from mcp.server.fastmcp import FastMCP

from ..config.env import truthy
from ..config.local import ServerConfig
from ..domain.safety.write_guard import WriteGuard
from ..infrastructure.cvcue.client import CvcueClient
from ..infrastructure.persistence.file_notes import FileNotes
from ..presentation.mcp.instructions import INSTRUCTIONS
from ..presentation.mcp.registry import ToolDependencies, register_all
from .tooling import common_tool_settings

log = logging.getLogger(__name__)


def _write_guard(cfg: ServerConfig) -> WriteGuard | None:
    if not truthy(os.environ.get("CVCUE_WRITE_GUARD"), default=False):
        return None
    creds = cfg.credentials
    return WriteGuard(secrets.token_bytes(32), "local", f"CV-CUE {creds.base_url or '(auto)'} as {creds.key_id}")


def create_server(cfg: ServerConfig) -> FastMCP:
    """
    Build the local FastMCP server.

    The multi-tenant hosted app is built by hosted.build_app.
    """
    state: dict = {"client": None}

    @asynccontextmanager
    async def lifespan(_app: FastMCP) -> AsyncIterator[dict]:
        async with CvcueClient(cfg.credentials) as c:
            state["client"] = c
            log.info("CV-CUE client ready → %s", cfg.credentials.base_url or "(Launchpad discovery)")
            yield {"client": c}
        state["client"] = None
        log.info("CV-CUE client closed")

    def get_client() -> CvcueClient:
        client = state["client"]
        if client is None:
            raise RuntimeError("CV-CUE client is not initialised — server still starting up")
        return client

    mcp = FastMCP(name="cv-cue-mcp", instructions=INSTRUCTIONS, lifespan=lifespan)
    guard = _write_guard(cfg)
    notes = FileNotes(os.environ.get("CVCUE_NOTES_PATH") or "~/.cvcue-mcp/notes.json")
    register_all(mcp, ToolDependencies(
        gateway=get_client,
        writes_enabled=lambda: cfg.enable_writes,
        guard=lambda: guard,
        notes=lambda: notes,
        **common_tool_settings(cfg.openapi_spec_path),
    ))

    log.info("Server ready — transport: %s, writes %s, write guard %s", cfg.transport,
             "ENABLED" if cfg.enable_writes else "disabled", "on" if guard else "off")
    return mcp
