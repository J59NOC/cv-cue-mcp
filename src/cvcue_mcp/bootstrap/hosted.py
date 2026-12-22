"""
Hosted, multi-tenant mode: a sign-in web app plus an OAuth-protected MCP endpoint.

Two ways to reach /mcp:
  1. OAuth (Claude custom connector, Claude Code /mcp login, ...)
     The user signs in with Google, saves CV-CUE API keys ("connections") in the
     dashboard, and approves the MCP client. Each request then uses the user's
     default connection. Keys are AES-GCM encrypted at rest and never sent to the client.
  2. Bring your own key (no account)
     Authorization: Bearer <key_id>:<key_value>  (or X-CVCUE-Key-Id / X-CVCUE-Key-Value)
     X-CVCUE-Base-URL, X-CVCUE-CID, X-CVCUE-Enable-Writes, X-CVCUE-Write-Guard are optional.

Operator environment
  CVCUE_PUBLIC_URL             public origin, e.g. https://cv-cue-mcp.fly.dev (required)
  CVCUE_MASTER_KEY             32-byte base64url key encrypting stored API keys (required)
  CVCUE_SESSION_SECRET         secret for signing browser session cookies (required)
  GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET   Google OAuth client for sign-in
  CVCUE_DB_PATH                SQLite file (default /data/cvcue.db)
  CVCUE_ENABLE_WRITES          ceiling: false (default) keeps everything read-only
  CVCUE_ALLOWED_HOST_SUFFIXES  comma list, default ".wifi.arista.com"
  CVCUE_POOL_MAX / CVCUE_POOL_IDLE_TTL       session cache size / idle seconds
  CVCUE_DEV_LOGIN              true enables a password-less dev sign-in (localhost only)
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from functools import partial

from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions, RevocationOptions
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp

from ..application.hosted.caller import CallerResolver, current_caller
from ..application.hosted.connections import ConnectionService
from ..config.hosted import HostedSettings
from ..domain.tenancy.credentials import CvcueCredentials
from ..infrastructure.cvcue.client import CvcueClient
from ..infrastructure.cvcue.pool import ClientPool
from ..infrastructure.google import GoogleSignIn
from ..infrastructure.persistence.cipher import Cipher
from ..infrastructure.persistence.database import Database
from ..infrastructure.persistence.repositories import SqliteConnections, SqliteNotes, SqliteOAuth, SqliteUsers
from ..infrastructure.spec_loader import load_catalog
from ..presentation.mcp.instructions import HOSTED_NOTE
from ..presentation.mcp.registry import build_toolbox
from ..presentation.mcp.server import create_mcp
from ..presentation.mcp.toolkit import Toolbox
from ..presentation.mcp.tools import connections as connection_tools
from ..presentation.web.middleware import CredentialMiddleware, RegistrationRateLimit
from ..presentation.web.oauth import SCOPE, CvcueOAuthProvider
from ..presentation.web.routes import WebDependencies, build_routes

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class AppState:
    """The hosted app's long-lived parts."""

    settings: HostedSettings
    db: Database
    connections: SqliteConnections
    oauth: SqliteOAuth
    pool: ClientPool


def _build_mcp(toolbox: Toolbox, settings: HostedSettings, provider: CvcueOAuthProvider) -> FastMCP:
    return create_mcp(
        toolbox,
        note=HOSTED_NOTE,
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        auth_server_provider=provider,
        auth=AuthSettings(
            issuer_url=settings.public_url,
            resource_server_url=f"{settings.public_url}/mcp",
            validate_token_resource=False,
            service_documentation_url="https://sharanmahadevan.github.io/cv-cue-mcp/",
            client_registration_options=ClientRegistrationOptions(
                enabled=True, valid_scopes=[SCOPE], default_scopes=[SCOPE]),
            revocation_options=RevocationOptions(enabled=True),
        ),
    )


def _add_lifespan(inner: Starlette, state: AppState) -> None:
    """Database housekeeping on startup, log out of CV-CUE on shutdown."""
    settings, inner_lifespan = state.settings, inner.router.lifespan_context

    @asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        async with inner_lifespan(app):
            await asyncio.to_thread(state.oauth.purge_expired)
            if n := await asyncio.to_thread(state.connections.upgrade_encryption):
                log.info("Re-encrypted %d stored key(s) with per-record keys", n)
            log.info("Hosted app ready at %s — Google sign-in %s, writes %s", settings.public_url,
                     "on" if settings.google_enabled else "OFF", "allowed" if settings.allow_writes else "disabled")
            try:
                yield
            finally:
                await state.pool.close()

    inner.router.lifespan_context = lifespan


class HostedApp(SessionMiddleware):
    """The complete ASGI app. Its parts are exposed for tests and scripts."""

    def __init__(self, app: ASGIApp, *, state: AppState, inner: Starlette, toolbox: Toolbox) -> None:
        settings = state.settings
        super().__init__(app, secret_key=settings.session_secret, session_cookie="cvcue_session",
                         max_age=14 * 24 * 3600, same_site="lax",
                         https_only=settings.public_url.startswith("https://"))
        self.state = state
        self.inner = inner
        self.toolbox = toolbox


def build_app(settings: HostedSettings,
              new_client: Callable[[CvcueCredentials], CvcueClient] = CvcueClient) -> HostedApp:
    dashboard_url = f"{settings.public_url}/dashboard"

    db = Database(settings.db_path)
    users, oauth = SqliteUsers(db), SqliteOAuth(db)
    connections = SqliteConnections(db, Cipher(settings.master_key))
    pool = ClientPool(settings.pool_max, settings.pool_idle_ttl, new_client)
    state = AppState(settings, db, connections, oauth, pool)

    guard_secret = hmac.new(settings.session_secret.encode(), b"cv-cue-mcp write guard", hashlib.sha256).digest()
    callers = CallerResolver(connections, pool, guard_secret, partial(SqliteNotes, db),
                             allow_writes=settings.allow_writes, dashboard_url=dashboard_url)
    connection_service = ConnectionService(users, connections, pool, new_client, allow_writes=settings.allow_writes,
                                           allowed_host_suffixes=settings.allowed_host_suffixes)

    provider = CvcueOAuthProvider(oauth, settings.public_url)
    toolbox = build_toolbox(current_caller, partial(load_catalog, settings.tools.spec_path), settings.tools)
    connection_tools.register(toolbox, connection_service, current_caller, dashboard_url)
    mcp = _build_mcp(toolbox, settings, provider)

    async def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "sessions": len(pool)})

    inner = mcp.streamable_http_app()
    inner.router.routes.append(Route("/healthz", healthz, methods=["GET"]))
    inner.router.routes.extend(build_routes(WebDependencies(
        settings=settings, users=users, connections=connection_service, oauth=oauth, provider=provider,
        google=GoogleSignIn(settings.google_client_id, settings.google_client_secret,
                            f"{settings.public_url}/auth/google/callback"),
    )))
    _add_lifespan(inner, state)

    app = CredentialMiddleware(inner, settings, provider, callers, mcp.settings.streamable_http_path)
    app = RegistrationRateLimit(app, per_minute=settings.registrations_per_minute)
    return HostedApp(app, state=state, inner=inner, toolbox=toolbox)
