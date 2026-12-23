"""
The local server (stdio, or HTTP for a single user): one CV-CUE client for the
process, using this machine's credentials.
"""

from __future__ import annotations

import logging
import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from functools import partial

from mcp.server.fastmcp import FastMCP
from starlette.types import ASGIApp

from ..application.caller import Caller
from ..config.local import ServerConfig
from ..domain.safety.write_guard import WriteGuard
from ..domain.tenancy.credentials import CvcueCredentials
from ..infrastructure.cvcue.client import CvcueClient
from ..infrastructure.persistence.file_notes import FileNotes
from ..infrastructure.spec_loader import load_catalog
from ..presentation.mcp.registry import build_toolbox
from ..presentation.mcp.server import create_mcp
from ..presentation.web.bearer import SharedTokenAuth

log = logging.getLogger(__name__)

_WRITES_HINT = "Set CVCUE_ENABLE_WRITES=true in the server's environment (or .env) and restart it."


class SharedClient:
    """One client for every MCP session: opened by the first, closed when the last one ends."""

    def __init__(self, creds: CvcueCredentials, new_client: Callable[[CvcueCredentials], CvcueClient]) -> None:
        self._creds = creds
        self._new_client = new_client
        self._sessions = 0
        self.client: CvcueClient | None = None

    @asynccontextmanager
    async def lifespan(self, _app: FastMCP) -> AsyncIterator[None]:
        """Over HTTP this runs once per MCP session."""
        if self.client is None:
            self.client = await self._new_client(self._creds).__aenter__()
            log.info("CV-CUE client ready → %s", self._creds.base_url or "(Launchpad discovery)")
        client = self.client
        self._sessions += 1
        try:
            yield
        finally:
            self._sessions -= 1
            if self._sessions == 0:
                self.client = None
                await client.__aexit__(None, None, None)
                log.info("CV-CUE client closed")


def _write_guard(cfg: ServerConfig) -> WriteGuard | None:
    if not cfg.write_guard:
        return None
    creds = cfg.credentials
    return WriteGuard(secrets.token_bytes(32), "local", f"CV-CUE {creds.base_url or '(auto)'} as {creds.login_name}")


def create_server(cfg: ServerConfig, new_client: Callable[[CvcueCredentials], CvcueClient] = CvcueClient) -> FastMCP:
    """
    Build the local FastMCP server.

    The multi-tenant hosted app is built by hosted.build_app.
    """
    shared = SharedClient(cfg.credentials, new_client)
    guard, notes = _write_guard(cfg), FileNotes(cfg.notes_path)

    def caller() -> Caller:
        return Caller(shared.client, problem="The CV-CUE client isn't ready: the server is still starting up.",
                      writes=cfg.enable_writes, writes_hint=_WRITES_HINT, guard=guard, notes=notes)

    toolbox = build_toolbox(caller, partial(load_catalog, cfg.tools.spec_path), cfg.tools)
    # The host has to be known here: FastMCP only accepts localhost Host headers when it is a local address
    mcp = create_mcp(toolbox, lifespan=shared.lifespan, host=cfg.http_host, port=cfg.http_port)
    log.info("Server ready — transport: %s, writes %s, write guard %s", cfg.transport,
             "ENABLED" if cfg.enable_writes else "disabled", "on" if guard else "off")
    return mcp


def http_app(mcp: FastMCP, auth_token: str) -> ASGIApp:
    """The server over streamable HTTP; with a token, callers have to send it."""
    app = mcp.streamable_http_app()
    return SharedTokenAuth(app, auth_token) if auth_token else app
