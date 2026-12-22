"""ASGI middleware: who is calling /mcp, and a brake on OAuth client registrations."""

from __future__ import annotations

import time

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from ...application.hosted.caller import Caller, CallerResolver, reset_current_caller, set_current_caller
from ...config.hosted import HostedSettings
from ...domain.tenancy.credentials import CredentialError
from .byok import byok_guard, parse_byok
from .oauth import CvcueOAuthProvider, is_byok_token

_WINDOW = 60          # seconds
_MAX_TRACKED_IPS = 10_000


class CredentialMiddleware:
    """For /mcp requests, resolve the caller's CV-CUE client before the MCP app runs."""

    def __init__(self, app: ASGIApp, settings: HostedSettings, oauth: CvcueOAuthProvider, callers: CallerResolver,
                 mcp_path: str = "/mcp") -> None:
        self.app = app
        self.settings = settings
        self.oauth = oauth
        self.callers = callers
        self.mcp_path = mcp_path.rstrip("/")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or not (path == self.mcp_path or path.startswith(self.mcp_path + "/")):
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        kid, kval = headers.get("x-cvcue-key-id"), headers.get("x-cvcue-key-value")
        if kid and kval and not headers.get("authorization"):
            MutableHeaders(scope=scope)["authorization"] = f"Bearer {kid.strip()}:{kval.strip()}"
            headers = Headers(scope=scope)
        auth = headers.get("authorization") or ""
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        try:
            caller = await self._resolve(token, headers)
        except CredentialError as exc:
            await JSONResponse({"error": str(exc)}, status_code=exc.status)(scope, receive, send)
            return
        reset = set_current_caller(caller) if caller else None
        try:
            await self.app(scope, receive, send)       # SDK auth middleware 401s missing/invalid tokens
        finally:
            if reset is not None:
                reset_current_caller(reset)
            if caller:
                self.callers.release(caller)

    async def _resolve(self, token: str, headers: Headers) -> Caller | None:
        if not token:
            return None
        if is_byok_token(token):
            creds, writes = parse_byok(token, headers, self.settings)
            return await self.callers.for_raw_key(creds, writes=writes, guarded=byok_guard(headers))
        access = await self.oauth.load_access_token(token)
        if access is None or not access.subject:
            return None
        return await self.callers.for_user(access.subject)


class RegistrationRateLimit:
    """Limit OAuth dynamic client registrations (POST /register) per client IP."""

    def __init__(self, app: ASGIApp, per_minute: int = 5, path: str = "/register") -> None:
        self.app, self.limit, self.path = app, per_minute, path
        self._hits: dict[str, list[float]] = {}

    @staticmethod
    def client_ip(scope: Scope) -> str:
        h = Headers(scope=scope)
        return (h.get("fly-client-ip") or (h.get("x-forwarded-for") or "").split(",")[0].strip()
                or (scope.get("client") or ("?",))[0])

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope.get("method") == "POST" and scope.get("path") == self.path:
            ip, now = self.client_ip(scope), time.monotonic()
            hits = [t for t in self._hits.get(ip, []) if now - t < _WINDOW]
            if len(hits) >= self.limit:
                retry = int(_WINDOW - (now - hits[0])) + 1
                await JSONResponse({"error": "too_many_requests",
                                    "error_description": "Too many client registrations; try again shortly."},
                                   status_code=429, headers={"Retry-After": str(retry)})(scope, receive, send)
                return
            hits.append(now)
            self._hits[ip] = hits
            if len(self._hits) > _MAX_TRACKED_IPS:       # drop idle IPs
                self._hits = {k: v for k, v in self._hits.items() if v and now - v[-1] < _WINDOW}
        await self.app(scope, receive, send)
