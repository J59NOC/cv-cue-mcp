"""Browser routes: Google sign-in, dashboard, connection management, OAuth consent."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
from dataclasses import dataclass
from urllib.parse import urlsplit

from mcp.server.auth.provider import AuthorizeError
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

from ...application.hosted.connections import ConnectionService
from ...application.hosted.ports import IdentityProvider, OAuthRepository
from ...config.hosted import HostedSettings
from ...domain.errors import DomainError
from ...domain.tenancy.accounts import Connection, User, UserRepository, default_of
from . import pages
from .oauth import CvcueOAuthProvider

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class WebDependencies:
    settings: HostedSettings
    users: UserRepository
    connections: ConnectionService
    oauth: OAuthRepository
    provider: CvcueOAuthProvider
    google: IdentityProvider


def _safe_next(url: str | None) -> str:
    """Only allow same-site relative redirects."""
    if url and url.startswith("/") and not url.startswith("//") and "\\" not in url:
        return url
    return "/dashboard"


def _csrf(request: Request) -> str:
    tok = request.session.get("csrf")
    if not tok:
        tok = request.session["csrf"] = secrets.token_urlsafe(24)
    return tok


def _same(given: str, expected: str | None) -> bool:
    """Compare a token in constant time. False when none was issued."""
    return bool(expected) and secrets.compare_digest(given.encode(), expected.encode())


async def _check_csrf(request: Request) -> dict:
    form = dict(await request.form())
    if not _same(str(form.get("csrf", "")), request.session.get("csrf")):
        raise PermissionError("Your session expired. Reload the page and try again.")
    return form


def html(body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(body, status, headers={
        "Cache-Control": "no-store",
        "X-Frame-Options": "DENY",
        "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                                   "img-src 'self' data:; "
                                   "form-action 'self' https: http://localhost:* http://127.0.0.1:*; "
                                   "frame-ancestors 'none'",
        "Referrer-Policy": "same-origin",
    })

def flash(request: Request, kind: str, text: str) -> None:
    request.session["flash"] = [kind, text]


class WebRoutes:
    def __init__(self, deps: WebDependencies) -> None:
        self.cfg = deps.settings
        self.users = deps.users
        self.connections = deps.connections
        self.oauth = deps.oauth
        self.provider = deps.provider
        self.google = deps.google

    def routes(self) -> list[Route]:
        return [
            Route("/", self.home, methods=["GET"]),
            Route("/terms", self.legal, methods=["GET"]),
            Route("/privacy", self.legal, methods=["GET"]),
            Route("/faq", self.faq, methods=["GET"]),
            Route("/auth/google", self.google_start, methods=["GET"]),
            Route("/auth/google/callback", self.google_callback, methods=["GET"]),
            Route("/auth/dev", self.dev_login, methods=["POST"]),
            Route("/logout", self.logout, methods=["POST"]),
            Route("/dashboard", self.dashboard, methods=["GET"]),
            Route("/connections", self.add_connection, methods=["POST"]),
            Route("/connections/{cid}/{action}", self.conn_action, methods=["POST"]),
            Route("/grants/revoke", self.revoke_grant, methods=["POST"]),
            Route("/grants/revoke-all", self.revoke_all, methods=["POST"]),
            Route("/account/delete", self.delete_account, methods=["POST"]),
            Route("/consent", self.consent_get, methods=["GET"]),
            Route("/consent", self.consent_post, methods=["POST"]),
        ]

    async def current_user(self, request: Request) -> User | None:
        uid = request.session.get("uid")
        return await asyncio.to_thread(self.users.get, uid) if uid else None

    # ---------------------------------------------------------------- landing

    async def home(self, request: Request) -> Response:
        if await self.current_user(request):
            return RedirectResponse("/dashboard", 303)
        return html(pages.landing(_safe_next(request.query_params.get("next")),
                                  google_enabled=self.cfg.google_enabled,
                                  dev_login=self.cfg.dev_login, error=request.query_params.get("error")))

    async def legal(self, request: Request) -> Response:
        return html(pages.legal(request.url.path.strip("/")))

    async def faq(self, _: Request) -> Response:
        return html(pages.faq())

    # ----------------------------------------------------------- google login

    async def google_start(self, request: Request) -> Response:
        if not self.cfg.google_enabled:
            return RedirectResponse("/?error=Google+sign-in+is+not+configured", 303)
        if request.query_params.get("agree") != "1":
            return RedirectResponse("/?error=Please+accept+the+terms+to+continue", 303)
        st = secrets.token_urlsafe(24)
        request.session["g_state"] = st
        request.session["next"] = _safe_next(request.query_params.get("next"))
        return RedirectResponse(self.google.authorization_url(st), 303)

    async def google_callback(self, request: Request) -> Response:
        p = request.query_params
        st = request.session.pop("g_state", None)
        if not _same(p.get("state", ""), st):
            return RedirectResponse("/?error=Sign-in+expired%2C+please+try+again", 303)
        if p.get("error") or not p.get("code"):
            return RedirectResponse("/?error=Google+sign-in+was+cancelled", 303)
        try:
            info = await self.google.fetch_profile(p["code"])
        except Exception as exc:
            log.warning("Google sign-in failed: %s", exc)
            log.debug("Google sign-in failure", exc_info=True)
            return RedirectResponse("/?error=Google+sign-in+failed", 303)
        if not info.get("sub") or not info.get("email") or not info.get("email_verified"):
            return RedirectResponse("/?error=Your+Google+email+is+not+verified", 303)
        user = await asyncio.to_thread(self.users.upsert, info["sub"], info["email"], info.get("name"))
        nxt = _safe_next(request.session.get("next"))
        request.session.clear()
        request.session["uid"] = user.id
        return RedirectResponse(nxt, 303)

    async def dev_login(self, request: Request) -> Response:
        if not self.cfg.dev_login:
            return Response(status_code=404)
        form = dict(await request.form())
        email = str(form.get("email", "")).strip()[:120] or "dev@example.com"
        user = await asyncio.to_thread(self.users.upsert, f"dev:{email}", email, "Developer")
        request.session.clear()
        request.session["uid"] = user.id
        return RedirectResponse(_safe_next(str(form.get("next", ""))), 303)

    async def logout(self, request: Request) -> Response:
        with contextlib.suppress(PermissionError):
            await _check_csrf(request)
        request.session.clear()
        return RedirectResponse("/", 303)

    # -------------------------------------------------------------- dashboard

    async def dashboard(self, request: Request) -> Response:
        user = await self.current_user(request)
        if not user:
            return RedirectResponse("/?next=/dashboard", 303)
        rid = request.query_params.get("return")
        if rid:
            request.session["return_to"] = f"/consent?request={rid}"
        conns = await self.connections.list(user.id)
        grants = await asyncio.to_thread(self.oauth.active_grants, user.id)
        fl = request.session.pop("flash", None)
        return html(pages.dashboard(user, conns, grants, csrf=_csrf(request), mcp_url=f"{self.cfg.public_url}/mcp",
                                    writes_allowed=self.cfg.allow_writes, flash=tuple(fl) if fl else None))

    async def add_connection(self, request: Request) -> Response:
        user = await self.current_user(request)
        if not user:
            return RedirectResponse("/", 303)
        try:
            f = await _check_csrf(request)
        except PermissionError as exc:
            flash(request, "err", str(exc))
            return RedirectResponse("/dashboard", 303)

        def field(key: str) -> str:
            return str(f.get(key, "")).strip()

        name = field("name")
        try:
            ok, msg = await self.connections.add(
                user.id, name=name, key_id=field("key_id"), key_value=field("key_value"),
                base_url=field("base_url"), cid=field("cid"),
                allow_writes=f.get("allow_writes") == "1", write_guard=f.get("write_guard") == "1")
        except DomainError as exc:
            flash(request, "err", str(exc))
            return RedirectResponse("/dashboard", 303)
        flash(request, "ok" if ok else "err",
              f"Saved “{name}”. " + (msg if ok else f"Test failed: {msg}. Check the key, then test again."))
        back = request.session.pop("return_to", None)
        return RedirectResponse(back if ok and back else "/dashboard", 303)

    async def conn_action(self, request: Request) -> Response:
        user = await self.current_user(request)
        if not user:
            return RedirectResponse("/", 303)
        try:
            f = await _check_csrf(request)
        except PermissionError as exc:
            flash(request, "err", str(exc))
            return RedirectResponse("/dashboard", 303)
        action = request.path_params["action"]
        conn = await self.connections.get(user.id, request.path_params["cid"])
        if not conn:
            flash(request, "err", "Connection not found.")
        elif done := await self._apply(action, conn, f):
            flash(request, *done)
        return RedirectResponse("/dashboard", 303)

    async def _apply(self, action: str, conn: Connection, form: dict) -> tuple[str, str] | None:
        """Run one dashboard action; returns the flash message (kind, text), or None if there was nothing to do."""
        if action == "test":
            ok, msg = await self.connections.test(conn)
            return "ok" if ok else "err", f"{conn.name}: {msg}"
        if action == "default":
            await self.connections.make_default(conn)
            return "ok", f"Claude will now use “{conn.name}”."
        if action == "delete":
            await self.connections.delete(conn)
            return "ok", f"Deleted “{conn.name}”."
        if action == "writes" and self.cfg.allow_writes:
            allow = form.get("allow") == "1"
            await self.connections.set_writes(conn, allow=allow)
            return "ok", f"Writes {'enabled' if allow else 'disabled'} for “{conn.name}”."
        if action == "guard" and self.cfg.allow_writes:
            on = form.get("on") == "1"
            await self.connections.set_write_guard(conn, on=on)
            return "ok", f"Confirm-before-write {'on' if on else 'off'} for “{conn.name}”."
        return None

    async def revoke_grant(self, request: Request) -> Response:
        user = await self.current_user(request)
        if user:
            try:
                f = await _check_csrf(request)
                await asyncio.to_thread(self.oauth.revoke_client_for_user, user.id, str(f.get("client_id", "")))
                flash(request, "ok", "Disconnected. That app must be approved again to use your connections.")
            except PermissionError as exc:
                flash(request, "err", str(exc))
        return RedirectResponse("/dashboard", 303)

    async def revoke_all(self, request: Request) -> Response:
        user = await self.current_user(request)
        if user:
            try:
                await _check_csrf(request)
                n = await asyncio.to_thread(self.oauth.revoke_user_tokens, user.id)
                flash(request, "ok", f"Disconnected every app ({n} token{'s' if n != 1 else ''} revoked). "
                                     "Each must be approved again.")
            except PermissionError as exc:
                flash(request, "err", str(exc))
        return RedirectResponse("/dashboard", 303)

    async def delete_account(self, request: Request) -> Response:
        user = await self.current_user(request)
        if not user:
            return html(pages.message(
                "You're signed out", "Your session expired, so nothing was deleted. Sign in and try again.",
                "/", "Sign in"), 400)
        try:
            await _check_csrf(request)
        except PermissionError as exc:
            flash(request, "err", str(exc))
            return RedirectResponse("/dashboard", 303)
        await self.connections.delete_account(user.id)
        request.session.clear()
        return html(pages.message(
            "Account deleted", "Your account, stored keys and app approvals are gone.", "/", "Home"))

    # ---------------------------------------------------------------- consent

    async def consent_get(self, request: Request) -> Response:
        rid = request.query_params.get("request", "")
        req = await asyncio.to_thread(self.oauth.get_request, rid)
        if req is None:
            return html(pages.message(
                "Request expired", "This approval link has expired. Start again from your app."), 400)
        user = await self.current_user(request)
        if not user:
            return RedirectResponse(f"/?next=/consent%3Frequest%3D{rid}", 303)
        client_id, params = req
        client = await asyncio.to_thread(self.oauth.get_client, client_id) or {}
        conns = await self.connections.list(user.id)
        return html(pages.consent(
            user, client_name=client.get("client_name") or "An MCP client",
            redirect_host=urlsplit(params["redirect_uri"]).netloc, rid=rid, csrf=_csrf(request),
            default=default_of(conns), n_conns=len(conns), writes_allowed=self.cfg.allow_writes))

    async def consent_post(self, request: Request) -> Response:
        user = await self.current_user(request)
        if not user:
            return RedirectResponse("/", 303)
        try:
            f = await _check_csrf(request)
        except PermissionError as exc:
            return html(pages.message("Session expired", str(exc)), 400)
        rid = str(f.get("request", ""))
        if f.get("decision") != "allow":
            url = await asyncio.to_thread(self.provider.deny, rid)
            return RedirectResponse(url, 303) if url else html(pages.message("Request expired", "Start again."), 400)
        if not await self.connections.list(user.id):
            return RedirectResponse(f"/dashboard?return={rid}", 303)
        try:
            url = await asyncio.to_thread(self.provider.approve, rid, user.id)
        except AuthorizeError as exc:
            return html(pages.message("Request expired", exc.error_description or str(exc)), 400)
        return RedirectResponse(url, 303)


def build_routes(deps: WebDependencies) -> list[Route]:
    return WebRoutes(deps).routes()
