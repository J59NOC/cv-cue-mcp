"""Browser routes: Google sign-in, dashboard, connection management, OAuth consent."""

from __future__ import annotations

import asyncio
import logging
import secrets
from dataclasses import dataclass
from urllib.parse import urlsplit

from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

from ...application.hosted.connections import ConnectionService
from ...application.ports import IdentityProvider, OAuthRepository
from ...config.hosted import HostedSettings
from ...domain.errors import DomainError
from ...domain.tenancy.accounts import UserRepository, default_of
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


async def _check_csrf(request: Request) -> dict:
    form = dict(await request.form())
    if not secrets.compare_digest(str(form.get("csrf", "")), request.session.get("csrf", "") or "-"):
        raise PermissionError("Your session expired. Reload the page and try again.")
    return form


def build_routes(deps: WebDependencies) -> list[Route]:
    cfg, users, connections = deps.settings, deps.users, deps.connections
    oauth, provider = deps.oauth, deps.provider

    async def db(fn, *a):  # noqa: ANN001, ANN202
        return await asyncio.to_thread(fn, *a)

    async def current_user(request: Request):  # noqa: ANN202
        uid = request.session.get("uid")
        return await db(users.get, uid) if uid else None

    def html(body: str, status: int = 200) -> HTMLResponse:
        return HTMLResponse(body, status, headers={
            "Cache-Control": "no-store",
            "X-Frame-Options": "DENY",
            "Content-Security-Policy": "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                                       "img-src 'self' data:; form-action 'self' https: http://localhost:* http://127.0.0.1:*; "
                                       "frame-ancestors 'none'",
            "Referrer-Policy": "same-origin",
        })

    def flash(request: Request, kind: str, text: str) -> None:
        request.session["flash"] = [kind, text]

    # ---------------------------------------------------------------- landing

    async def home(request: Request) -> Response:
        if await current_user(request):
            return RedirectResponse("/dashboard", 303)
        return html(pages.landing(_safe_next(request.query_params.get("next")), cfg.google_enabled,
                                  cfg.dev_login, request.query_params.get("error")))

    async def legal(request: Request) -> Response:
        return html(pages.legal(request.url.path.strip("/")))

    async def faq(_: Request) -> Response:
        return html(pages.faq())

    # ----------------------------------------------------------- google login

    async def google_start(request: Request) -> Response:
        if not cfg.google_enabled:
            return RedirectResponse("/?error=Google+sign-in+is+not+configured", 303)
        if request.query_params.get("agree") != "1":
            return RedirectResponse("/?error=Please+accept+the+terms+to+continue", 303)
        st = secrets.token_urlsafe(24)
        request.session["g_state"] = st
        request.session["next"] = _safe_next(request.query_params.get("next"))
        return RedirectResponse(deps.google.authorization_url(st), 303)

    async def google_callback(request: Request) -> Response:
        p = request.query_params
        st = request.session.pop("g_state", None)
        if not st or not secrets.compare_digest(p.get("state", ""), st):
            return RedirectResponse("/?error=Sign-in+expired%2C+please+try+again", 303)
        if p.get("error") or not p.get("code"):
            return RedirectResponse("/?error=Google+sign-in+was+cancelled", 303)
        try:
            info = await deps.google.fetch_profile(p["code"])
        except Exception as exc:  # noqa: BLE001
            log.warning("Google sign-in failed: %s", exc)
            return RedirectResponse("/?error=Google+sign-in+failed", 303)
        if not info.get("sub") or not info.get("email") or not info.get("email_verified"):
            return RedirectResponse("/?error=Your+Google+email+is+not+verified", 303)
        user = await db(users.upsert, info["sub"], info["email"], info.get("name"))
        nxt = _safe_next(request.session.get("next"))
        request.session.clear()
        request.session["uid"] = user.id
        return RedirectResponse(nxt, 303)

    async def dev_login(request: Request) -> Response:
        if not cfg.dev_login:
            return Response(status_code=404)
        form = dict(await request.form())
        email = str(form.get("email", "")).strip()[:120] or "dev@example.com"
        user = await db(users.upsert, f"dev:{email}", email, "Developer")
        request.session.clear()
        request.session["uid"] = user.id
        return RedirectResponse(_safe_next(str(form.get("next", ""))), 303)

    async def logout(request: Request) -> Response:
        try:
            await _check_csrf(request)
        except PermissionError:
            pass
        request.session.clear()
        return RedirectResponse("/", 303)

    # -------------------------------------------------------------- dashboard

    async def dashboard(request: Request) -> Response:
        user = await current_user(request)
        if not user:
            return RedirectResponse("/?next=/dashboard", 303)
        rid = request.query_params.get("return")
        if rid:
            request.session["return_to"] = f"/consent?request={rid}"
        conns = await connections.list(user.id)
        grants = await db(oauth.active_grants, user.id)
        fl = request.session.pop("flash", None)
        return html(pages.dashboard(user, conns, grants, _csrf(request), f"{cfg.public_url}/mcp",
                                    cfg.allow_writes, tuple(fl) if fl else None))

    async def add_connection(request: Request) -> Response:
        user = await current_user(request)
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
            ok, msg = await connections.add(
                user.id, name, field("key_id"), field("key_value"), field("base_url"), field("cid"),
                allow_writes=f.get("allow_writes") == "1", write_guard=f.get("write_guard") == "1")
        except DomainError as exc:
            flash(request, "err", str(exc))
            return RedirectResponse("/dashboard", 303)
        flash(request, "ok" if ok else "err",
              f"Saved “{name}”. " + (msg if ok else f"Test failed: {msg}. Check the key, then test again."))
        back = request.session.pop("return_to", None)
        return RedirectResponse(back if ok and back else "/dashboard", 303)

    async def conn_action(request: Request) -> Response:
        user = await current_user(request)
        if not user:
            return RedirectResponse("/", 303)
        try:
            f = await _check_csrf(request)
        except PermissionError as exc:
            flash(request, "err", str(exc))
            return RedirectResponse("/dashboard", 303)
        action = request.path_params["action"]
        conn = await connections.get(user.id, request.path_params["cid"])
        if not conn:
            flash(request, "err", "Connection not found.")
        elif action == "test":
            ok, msg = await connections.test(conn)
            flash(request, "ok" if ok else "err", f"{conn.name}: {msg}")
        elif action == "default":
            await connections.make_default(conn)
            flash(request, "ok", f"Claude will now use “{conn.name}”.")
        elif action == "writes" and cfg.allow_writes:
            allow = f.get("allow") == "1"
            await connections.set_writes(conn, allow)
            flash(request, "ok", f"Writes {'enabled' if allow else 'disabled'} for “{conn.name}”.")
        elif action == "guard" and cfg.allow_writes:
            on = f.get("on") == "1"
            await connections.set_write_guard(conn, on)
            flash(request, "ok", f"Confirm-before-write {'on' if on else 'off'} for “{conn.name}”.")
        elif action == "delete":
            await connections.delete(conn)
            flash(request, "ok", f"Deleted “{conn.name}”.")
        return RedirectResponse("/dashboard", 303)

    async def revoke_grant(request: Request) -> Response:
        user = await current_user(request)
        if user:
            try:
                f = await _check_csrf(request)
                await db(oauth.revoke_client_for_user, user.id, str(f.get("client_id", "")))
                flash(request, "ok", "Disconnected. That app must be approved again to use your connections.")
            except PermissionError as exc:
                flash(request, "err", str(exc))
        return RedirectResponse("/dashboard", 303)

    async def revoke_all(request: Request) -> Response:
        user = await current_user(request)
        if user:
            try:
                await _check_csrf(request)
                n = await db(oauth.revoke_user_tokens, user.id)
                flash(request, "ok", f"Disconnected every app ({n} token{'s' if n != 1 else ''} revoked). "
                                     "Each must be approved again.")
            except PermissionError as exc:
                flash(request, "err", str(exc))
        return RedirectResponse("/dashboard", 303)

    async def delete_account(request: Request) -> Response:
        user = await current_user(request)
        if user:
            try:
                await _check_csrf(request)
            except PermissionError as exc:
                flash(request, "err", str(exc))
                return RedirectResponse("/dashboard", 303)
            await connections.delete_account(user.id)
            request.session.clear()
        return html(pages.message("Account deleted", "Your account, stored keys and app approvals are gone.", "/", "Home"))

    # ---------------------------------------------------------------- consent

    async def consent_get(request: Request) -> Response:
        rid = request.query_params.get("request", "")
        req = await db(oauth.get_request, rid)
        if req is None:
            return html(pages.message("Request expired", "This approval link has expired. Start again from your app."), 400)
        user = await current_user(request)
        if not user:
            return RedirectResponse(f"/?next=/consent%3Frequest%3D{rid}", 303)
        client_id, params = req
        client = await db(oauth.get_client, client_id) or {}
        conns = await connections.list(user.id)
        default = default_of(conns)
        return html(pages.consent(user, client.get("client_name") or "An MCP client",
                                  urlsplit(params["redirect_uri"]).netloc, rid, _csrf(request), default, len(conns),
                                  cfg.allow_writes))

    async def consent_post(request: Request) -> Response:
        user = await current_user(request)
        if not user:
            return RedirectResponse("/", 303)
        try:
            f = await _check_csrf(request)
        except PermissionError as exc:
            return html(pages.message("Session expired", str(exc)), 400)
        rid = str(f.get("request", ""))
        if f.get("decision") != "allow":
            url = await db(provider.deny, rid)
            return RedirectResponse(url, 303) if url else html(pages.message("Request expired", "Start again."), 400)
        if not await connections.list(user.id):
            return RedirectResponse(f"/dashboard?return={rid}", 303)
        try:
            url = await db(provider.approve, rid, user.id)
        except Exception as exc:  # noqa: BLE001
            return html(pages.message("Request expired", getattr(exc, "error_description", None) or str(exc)), 400)
        return RedirectResponse(url, 303)

    return [
        Route("/", home, methods=["GET"]),
        Route("/terms", legal, methods=["GET"]),
        Route("/privacy", legal, methods=["GET"]),
        Route("/faq", faq, methods=["GET"]),
        Route("/auth/google", google_start, methods=["GET"]),
        Route("/auth/google/callback", google_callback, methods=["GET"]),
        Route("/auth/dev", dev_login, methods=["POST"]),
        Route("/logout", logout, methods=["POST"]),
        Route("/dashboard", dashboard, methods=["GET"]),
        Route("/connections", add_connection, methods=["POST"]),
        Route("/connections/{cid}/{action}", conn_action, methods=["POST"]),
        Route("/grants/revoke", revoke_grant, methods=["POST"]),
        Route("/grants/revoke-all", revoke_all, methods=["POST"]),
        Route("/account/delete", delete_account, methods=["POST"]),
        Route("/consent", consent_get, methods=["GET"]),
        Route("/consent", consent_post, methods=["POST"]),
    ]
