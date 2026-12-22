import asyncio
import base64
import hashlib
import json
import os
import re
import secrets
import time
from functools import partial
from typing import Any, Self
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from mcp.server.auth.provider import TokenError
from mcp.shared.auth import OAuthClientInformationFull
from mcp.types import CallToolResult
from pytest_httpx import HTTPXMock
from starlette.datastructures import Headers

from cvcue_mcp.bootstrap.hosted import build_app
from cvcue_mcp.config.hosted import HostedSettings
from cvcue_mcp.config.tools import ToolSettings
from cvcue_mcp.domain.safety import write_guard
from cvcue_mcp.domain.safety.redaction import REDACTED
from cvcue_mcp.domain.tenancy.credentials import CredentialError, CvcueCredentials, UnreadableKeyError, check_base_url
from cvcue_mcp.infrastructure.cvcue.client import CvcueClient
from cvcue_mcp.infrastructure.cvcue.pool import ClientPool
from cvcue_mcp.infrastructure.persistence.cipher import Cipher
from cvcue_mcp.infrastructure.persistence.database import Database
from cvcue_mcp.infrastructure.persistence.repositories import SqliteConnections, SqliteUsers
from cvcue_mcp.presentation.web.byok import parse_byok
from cvcue_mcp.presentation.web.oauth import CvcueOAuthProvider

from .test_tools import result_of

BASE = "https://awm1.srv.wifi.arista.com/wifi/api"
PUBLIC = "http://localhost:8080"
TREE = {"rootLocationId": {"type": "locallocationid", "id": 0},
        "locations": {'{"type":"locallocationid","id":0}': {
            "type": "folderlocation", "name": "Root", "parentId": None}}}

RESPONSES = {
    "GET /system/version": {"version": "2026.10.23"},
    "GET /locations/tree": TREE,
    "POST /locations": {"type": "folderlocation", "id": {"type": "locallocationid", "id": 0},
                        "children": [{"type": "folderlocation", "name": "New",
                                      "id": {"type": "locallocationid", "id": 9}}]},
    "GET /ssid": {"pskPassphrase": "hunter2", "radiusSettingsPasswordOption": 0,
                  "coaSecret": None, "nested": [{"authPrimaryRadiusSecret": "s3"}]},
    "GET /big": [{"x": "y" * 1000}] * 200,
}

logins: list[str] = []
writes_sent: list[str] = []


def upstream(request: httpx.Request) -> httpx.Response:
    p = request.url.path.removeprefix("/wifi/api")
    if p == "/session" and request.method == "POST":
        key = json.loads(request.content)["keyId"]
        if key.startswith("BAD"):
            return httpx.Response(401, json={"error": "bad key"})
        logins.append(key)
        return httpx.Response(201, json={}, headers={"Set-Cookie": f"JSESSIONID={key}; Path=/"})
    if p == "/session":
        return httpx.Response(200, json={"role": "ADMINISTRATOR"})
    if request.method != "GET":
        writes_sent.append(f"{request.method} {p}")
    return httpx.Response(200, json=RESPONSES.get(f"{request.method} {p}", {}))


@pytest.fixture(autouse=True)
def clear_records() -> None:
    logins.clear()
    writes_sent.clear()


def settings(**kw: Any) -> HostedSettings:
    base = {"public_url": PUBLIC, "master_key": Cipher.generate_key(), "session_secret": "test-secret",
                "db_path": ":memory:", "dev_login": True}
    base.update(kw)
    return HostedSettings(**base)


MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


class Hosted:
    def __init__(self, s: HostedSettings) -> None:
        self.app = build_app(s, partial(CvcueClient, transport=httpx.MockTransport(upstream)))

    async def __aenter__(self) -> Self:
        inner = self.app.inner
        self._ls = inner.router.lifespan_context(inner)
        await self._ls.__aenter__()
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url=PUBLIC,
                                      follow_redirects=False)
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.http.aclose()
        await self._ls.__aexit__(*exc)

    async def call(self, tool: str, args: dict | None = None, auth: str | None = None, **extra: str) -> dict:
        body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args or {}}}
        h = {**MCP_HEADERS, **extra}
        if auth:
            h["Authorization"] = f"Bearer {auth}"
        r = await self.http.post("/mcp", json=body, headers=h)
        assert r.status_code == 200, r.text
        return result_of(CallToolResult.model_validate(r.json()["result"]))

    def csrf(self, html: str) -> str:
        return re.search(r'name=csrf value="([^"]+)"', html).group(1)

    async def dev_login(self, email: str = "ada@example.com") -> None:
        r = await self.http.post("/auth/dev", data={"email": email, "next": "/dashboard"})
        assert r.status_code == 303

    async def add_connection(self, name: str = "HQ", key: str = "K1", *, writes: bool = False,
                             guard: bool = False) -> httpx.Response:
        page = (await self.http.get("/dashboard")).text
        data = {"csrf": self.csrf(page), "name": name, "key_id": key, "key_value": "v", "base_url": BASE}
        if writes:
            data["allow_writes"] = "1"
        if guard:
            data["write_guard"] = "1"
        r = await self.http.post("/connections", data=data)
        assert r.status_code == 303
        return r

    async def oauth(self) -> dict:
        """Run DCR + authorize + consent + token exchange like Claude does. Returns the token response."""
        reg = (await self.http.post("/register", json={
            "client_name": "Claude", "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
            "grant_types": ["authorization_code", "refresh_token"], "response_types": ["code"],
            "token_endpoint_auth_method": "none"})).json()
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        r = await self.http.get("/authorize", params={
            "response_type": "code", "client_id": reg["client_id"], "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
            "code_challenge": challenge, "code_challenge_method": "S256", "state": "xyz", "scope": "cvcue",
            "resource": f"{PUBLIC}/mcp"})
        assert r.status_code == 302, r.text
        consent_url = r.headers["location"]
        assert consent_url.startswith(f"{PUBLIC}/consent?request=")
        page = await self.http.get(consent_url)
        assert page.status_code == 200
        assert "Approve access" in page.text
        assert "Claude" in page.text
        rid = parse_qs(urlsplit(consent_url).query)["request"][0]
        r = await self.http.post("/consent", data={"csrf": self.csrf(page.text), "request": rid, "decision": "allow"})
        assert r.status_code == 303
        cb = urlsplit(r.headers["location"])
        assert cb.netloc == "claude.ai"
        q = parse_qs(cb.query)
        assert q["state"] == ["xyz"]
        tok = (await self.http.post("/token", data={
            "grant_type": "authorization_code", "code": q["code"][0], "redirect_uri": "https://claude.ai/api/mcp/auth_callback",
            "client_id": reg["client_id"], "code_verifier": verifier})).json()
        assert tok["access_token"].startswith("cvmcp_at_")
        assert tok["refresh_token"].startswith("cvmcp_rt_")
        tok["client_id"] = reg["client_id"]
        return tok


# --- unit -----------------------------------------------------------------

def test_byok_parsing() -> None:
    s = settings(allow_writes=True)
    c, w = parse_byok("KEY-1:val:ue", Headers({"x-cvcue-enable-writes": "true"}), s)
    assert (c.key_id, c.key_value, w) == ("KEY-1", "val:ue", True)
    assert parse_byok("A:B", Headers({"x-cvcue-enable-writes": "true"}), settings())[1] is False


@pytest.mark.parametrize("url", [
    "http://x.wifi.arista.com/wifi/api", "https://evil.example.com/wifi/api", "https://wifi.arista.com.evil.io/x",
    "https://a.wifi.arista.com:8443/x", "https://u:p@a.wifi.arista.com/x",
    "https://a.wifi.arista.com:abc/x", "https://[a.wifi.arista.com/x",
    "https://a.wifi.arista.com/wifi/api?CID=1", "https://a.wifi.arista.com/wifi/api#x",
])
def test_base_url_allowlist(url: str) -> None:
    with pytest.raises(CredentialError):
        check_base_url(url, (".wifi.arista.com",))


def test_store_encrypts_and_isolates() -> None:
    db = Database(":memory:")
    users, st = SqliteUsers(db), SqliteConnections(db, Cipher(Cipher.generate_key()))
    u1, u2 = users.upsert("g1", "a@x", None), users.upsert("g2", "b@x", None)
    c = st.add(u1.id, name="HQ", key_id="KID", key_value="super-secret")
    raw = db.query("SELECT key_value_enc FROM connections")[0][0]
    assert b"super-secret" not in raw
    assert st.key_value(c) == "super-secret"
    assert st.get(u2.id, c.id) is None             # other users can't see it
    assert st.default(u1.id).id == c.id


def test_wrong_master_key_cannot_decrypt() -> None:
    db = Database(":memory:")
    u = SqliteUsers(db).upsert("g", "a@x", None)
    c = SqliteConnections(db, Cipher(Cipher.generate_key())).add(u.id, name="HQ", key_id="KID", key_value="secret")
    st = SqliteConnections(db, Cipher(Cipher.generate_key()))
    with pytest.raises(UnreadableKeyError):
        st.key_value(c)


# --- web + OAuth ------------------------------------------------------------

async def test_public_pages_and_metadata() -> None:
    async with Hosted(settings()) as h:
        r = await h.http.get("/")
        assert r.status_code == 200
        assert "Arista CV-CUE" in r.text
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
        assert (await h.http.get("/terms")).status_code == 200
        md = (await h.http.get("/.well-known/oauth-authorization-server")).json()
        assert md["registration_endpoint"].endswith("/register")
        assert "S256" in md["code_challenge_methods_supported"]
        pr = (await h.http.get("/.well-known/oauth-protected-resource/mcp")).json()
        assert pr["resource"] == f"{PUBLIC}/mcp"
        r = await h.http.post("/mcp", json={}, headers=MCP_HEADERS)
        assert r.status_code == 401
        assert "resource_metadata" in r.headers["www-authenticate"]
        assert (await h.http.get("/dashboard")).status_code == 303          # needs sign-in


async def test_google_sign_in(httpx_mock: HTTPXMock) -> None:
    httpx_mock.add_response(method="POST", url="https://oauth2.googleapis.com/token", json={"access_token": "g-at"})
    httpx_mock.add_response(url="https://openidconnect.googleapis.com/v1/userinfo",
                            match_headers={"Authorization": "Bearer g-at"},
                            json={"sub": "1", "email": "ada@example.com", "email_verified": True, "name": "Ada"})
    async with Hosted(settings(google_client_id="gid", google_client_secret="gsec")) as h:
        r = await h.http.get("/auth/google", params={"agree": "1", "next": "/dashboard?x=1"})
        url = urlsplit(r.headers["location"])
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        assert url.netloc == "accounts.google.com"
        assert q["client_id"] == "gid"
        assert q["response_type"] == "code"
        assert q["redirect_uri"] == f"{PUBLIC}/auth/google/callback"
        assert q["scope"] == "openid email profile"
        r = await h.http.get("/auth/google/callback", params={"state": q["state"], "code": "the-code"})
        assert r.status_code == 303
        assert r.headers["location"] == "/dashboard?x=1"
        sent = parse_qs(httpx_mock.get_requests()[0].content.decode())
        assert sent == {"code": ["the-code"], "client_id": ["gid"], "client_secret": ["gsec"],
                        "redirect_uri": [q["redirect_uri"]], "grant_type": ["authorization_code"]}
        assert "ada@example.com" in (await h.http.get("/dashboard")).text


async def test_dashboard_requires_csrf() -> None:
    async with Hosted(settings()) as h:
        await h.dev_login()
        r = await h.http.post("/connections", data={"csrf": "wrong", "name": "x", "key_id": "K", "key_value": "v"})
        assert r.status_code == 303
        page = (await h.http.get("/dashboard")).text
        assert "session expired" in page.lower()
        assert "No connections yet" in page


@pytest.mark.parametrize("token", ["-", "", "é"])
async def test_csrf_fails_before_a_token_is_issued(token: str) -> None:
    async with Hosted(settings()) as h:
        await h.http.post("/auth/dev", data={"email": "ada@example.com", "next": "/faq"})
        r = await h.http.post("/account/delete", data={"csrf": token})
        assert r.status_code == 303
        assert len(h.app.state.db.query("SELECT 1 FROM users")) == 1


async def test_google_callback_with_a_strange_state_is_refused() -> None:
    async with Hosted(settings(google_client_id="gid", google_client_secret="gs")) as h:
        await h.http.get("/auth/google", params={"agree": "1"})
        r = await h.http.get("/auth/google/callback", params={"state": "é", "code": "c"})
        assert r.status_code == 303
        assert "expired" in r.headers["location"]


async def test_codes_and_refresh_tokens_work_once_even_when_used_at_the_same_time() -> None:
    client = OAuthClientInformationFull(client_id="c", redirect_uris=["https://claude.ai/cb"])
    async with Hosted(settings()) as h:
        await h.dev_login()
        store = h.app.state.oauth
        provider = CvcueOAuthProvider(store, PUBLIC)
        store.save_code("code", {
            "client_id": "c", "user_id": h.app.state.db.query("SELECT id FROM users")[0]["id"], "scopes": ["cvcue"],
            "code_challenge": "x", "redirect_uri": "https://claude.ai/cb", "redirect_uri_provided_explicitly": True,
            "expires_at": time.time() + 60})
        codes = [await provider.load_authorization_code(client, "code") for _ in range(2)]
        results = await asyncio.gather(*(provider.exchange_authorization_code(client, c) for c in codes),
                                       return_exceptions=True)
        [issued] = [r for r in results if not isinstance(r, TokenError)]
        tokens = [await provider.load_refresh_token(client, issued.refresh_token) for _ in range(2)]
        results = await asyncio.gather(*(provider.exchange_refresh_token(client, t, []) for t in tokens),
                                       return_exceptions=True)
        assert sorted(isinstance(r, TokenError) for r in results) == [False, True]


async def test_full_oauth_flow_and_tools() -> None:
    async with Hosted(settings(allow_writes=True)) as h:
        await h.dev_login()
        await h.add_connection("HQ", "K1")
        page = (await h.http.get("/dashboard")).text
        assert "Connected as ADMINISTRATOR" in page
        assert "v" not in re.findall(r"<code>([^<]*)</code>", page)
        tok = await h.oauth()
        at = tok["access_token"]
        d = await h.call("cvcue_list_locations", auth=at)
        assert d["status"] == "ok"
        assert logins[-1] == "K1"
        # writes: connection is read-only by default
        d = await h.call("cvcue_create_location", {"name": "New", "parent_id": 0}, auth=at)
        assert d["error"]["code"] == "writes_disabled"
        assert f"for 'HQ' at {PUBLIC}/dashboard" in d["message"]
        # second connection + switching from Claude
        await h.add_connection("Lab", "K2", writes=True)
        d = await h.call("cvcue_list_connections", auth=at)
        assert [c["name"] for c in d["data"]["connections"]] == ["HQ", "Lab"]
        assert d["data"]["in_use"] == "HQ"
        d = await h.call("cvcue_use_connection", {"name": "lab"}, auth=at)
        assert d["status"] == "ok"
        d = await h.call("cvcue_create_location", {"name": "New", "parent_id": 0}, auth=at)
        assert d["status"] == "ok"
        assert d["data"]["id"] == 9
        assert logins[-1] == "K2"
        # refresh rotates tokens; old access token stops working
        new = (await h.http.post("/token", data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                                 "client_id": tok["client_id"]})).json()
        assert new["access_token"] != at
        r = await h.http.post("/mcp", json={}, headers={**MCP_HEADERS, "Authorization": f"Bearer {at}"})
        assert r.status_code == 401
        assert (await h.call("cvcue_list_locations", auth=new["access_token"]))["status"] == "ok"
        # disconnect from dashboard revokes it
        page = (await h.http.get("/dashboard")).text
        assert "Claude" in page
        await h.http.post("/grants/revoke", data={"csrf": h.csrf(page), "client_id": tok["client_id"]})
        r = await h.http.post(
            "/mcp", json={}, headers={**MCP_HEADERS, "Authorization": "Bearer " + new["access_token"]})
        assert r.status_code == 401


async def test_oauth_user_without_connection_gets_clear_error() -> None:
    async with Hosted(settings()) as h:
        await h.dev_login()
        page = await h.http.get("/consent?request=nope")
        assert page.status_code == 400
        await h.add_connection("HQ", "K1")
        tok = await h.oauth()
        page = (await h.http.get("/dashboard")).text
        for cid in re.findall(r"/connections/(c_[^/]+)/delete", page):
            await h.http.post(f"/connections/{cid}/delete", data={"csrf": h.csrf(page)})
        d = await h.call("cvcue_list_locations", auth=tok["access_token"])
        assert d["error"]["code"] == "not_connected"
        assert "/dashboard" in d["message"]


async def test_an_invalid_base_url_is_explained() -> None:
    bad = "https://a.wifi.arista.com:abc"
    async with Hosted(settings()) as h:
        r = await h.http.post("/mcp", json={}, headers={
            **MCP_HEADERS, "Authorization": "Bearer K:v", "X-CVCUE-Base-URL": bad})
        assert r.status_code == 400
        assert "not a valid URL" in r.json()["error"]
        await h.dev_login()
        page = (await h.http.get("/dashboard")).text
        r = await h.http.post("/connections", data={
            "csrf": h.csrf(page), "name": "HQ", "key_id": "K", "key_value": "v", "base_url": bad})
        assert r.status_code == 303
        assert "Base URL is not a valid URL" in (await h.http.get("/dashboard")).text


async def test_connection_names_are_unique_per_user() -> None:
    async with Hosted(settings()) as h:
        await h.dev_login()
        await h.add_connection("HQ", "K1")
        await h.add_connection(" hq ", "K2")
        assert "already have a connection named" in (await h.http.get("/dashboard")).text
        assert [r["key_id"] for r in h.app.state.db.query("SELECT key_id FROM connections")] == ["K1"]
        await h.dev_login("grace@example.com")
        await h.add_connection("HQ", "K3")            # another user's names don't matter
        assert len(h.app.state.db.query("SELECT 1 FROM connections")) == 2


async def test_switching_between_connections_saved_with_the_same_name() -> None:
    async with Hosted(settings()) as h:
        await h.dev_login()
        await h.add_connection("HQ", "K1")
        token = (await h.oauth())["access_token"]
        user_id = h.app.state.db.query("SELECT id FROM users")[0]["id"]
        for name, key in (("hq", "K2"), ("Lab", "K3"), ("Lab", "K4")):
            h.app.state.connections.add(user_id, name=name, key_id=key, key_value="v")
        d = await h.call("cvcue_use_connection", {"name": "hq"}, auth=token)
        assert d["data"] == {"default": "hq"}         # the exact spelling decides
        assert h.app.state.connections.default(user_id).key_id == "K2"
        d = await h.call("cvcue_use_connection", {"name": "lab"}, auth=token)
        assert d["status"] == "error"
        assert "K3, K4" in d["message"]
        assert h.app.state.connections.default(user_id).key_id == "K2"


async def test_users_are_isolated() -> None:
    async with Hosted(settings()) as h:
        await h.dev_login("ada@example.com")
        await h.add_connection("Ada", "KA")
        ada = await h.oauth()
        h.http.cookies.clear()
        await h.dev_login("bob@example.com")
        await h.add_connection("Bob", "KB")
        bob = await h.oauth()
        assert (await h.call("cvcue_list_connections", auth=ada["access_token"]))["data"]["in_use"] == "Ada"
        assert (await h.call("cvcue_list_connections", auth=bob["access_token"]))["data"]["in_use"] == "Bob"
        await h.call("cvcue_list_locations", auth=bob["access_token"])
        assert logins[-1] == "KB"


async def test_delete_account_revokes_everything() -> None:
    async with Hosted(settings()) as h:
        await h.dev_login()
        await h.add_connection()
        tok = await h.oauth()
        page = (await h.http.get("/dashboard")).text
        r = await h.http.post("/account/delete", data={"csrf": h.csrf(page)})
        assert "Account deleted" in r.text
        r = await h.http.post(
            "/mcp", json={}, headers={**MCP_HEADERS, "Authorization": "Bearer " + tok["access_token"]})
        assert r.status_code == 401


async def test_delete_account_when_signed_out_says_nothing_was_deleted() -> None:
    async with Hosted(settings()) as h:
        await h.dev_login()
        await h.add_connection()
        page = (await h.http.get("/dashboard")).text
        h.http.cookies.clear()                    # the session expired with the dashboard still open
        r = await h.http.post("/account/delete", data={"csrf": h.csrf(page)})
        assert r.status_code == 400
        assert "Account deleted" not in r.text
        assert "nothing was deleted" in r.text
        await h.dev_login()
        assert "HQ" in (await h.http.get("/dashboard")).text


# --- bring your own key -------------------------------------------------------

async def test_byok_still_works() -> None:
    async with Hosted(settings(allow_writes=True)) as h:
        d = await h.call("cvcue_list_locations", auth="K9:secret", **{"X-CVCUE-Base-URL": BASE})
        assert d["status"] == "ok"
        assert logins == ["K9"]
        d = await h.call("cvcue_list_locations", **{"X-CVCUE-Key-Id": "K8", "X-CVCUE-Key-Value": "v",
                                                    "X-CVCUE-Base-URL": BASE})
        assert d["status"] == "ok"
        assert logins[-1] == "K8"
        d = await h.call("cvcue_list_connections", auth="K9:secret", **{"X-CVCUE-Base-URL": BASE})
        assert d["status"] == "error"
        r = await h.http.post("/mcp", json={}, headers={**MCP_HEADERS, "Authorization": "Bearer A:B",
                                                         "X-CVCUE-Base-URL": "https://evil.example.com/x"})
        assert r.status_code == 400
        d = await h.call("cvcue_list_locations", auth="BAD:key", **{"X-CVCUE-Base-URL": BASE})
        assert d["status"] == "error"
        assert "rejected" in d["message"]


async def test_redaction_size_cap_and_writes_byok() -> None:
    async with Hosted(settings(allow_writes=True, tools=ToolSettings(max_response_chars=10_000))) as h:
        hb = {"X-CVCUE-Base-URL": BASE}
        d = await h.call("cvcue_api_read", {"path": "/ssid"}, auth="K:v", **hb)
        assert d["data"]["pskPassphrase"] == REDACTED
        assert d["data"]["radiusSettingsPasswordOption"] == 0
        assert d["data"]["nested"][0]["authPrimaryRadiusSecret"] == REDACTED
        d = await h.call("cvcue_api_write", {"method": "PUT", "path": "/ssid", "body": d["data"]}, auth="K:v",
                         **hb, **{"X-CVCUE-Enable-Writes": "true"})
        assert d["status"] == "error"
        assert "placeholder" in d["message"]
        d = await h.call("cvcue_api_read", {"path": "/big"}, auth="K:v", **hb)
        assert d["error"]["code"] == "response_too_large"
        assert d["error"]["details"]["shape"]["length"] == 200
        d = await h.call("cvcue_delete_location", {"location_id": 9, "confirm": True}, auth="K:v", **hb)
        assert d["status"] == "error"
        assert "disabled" in d["message"]


# --- write guard, notes, hardening -------------------------------------------

async def test_write_guard_previews_then_executes() -> None:
    async with Hosted(settings(allow_writes=True)) as h:
        await h.dev_login()
        await h.add_connection("HQ", "K1", writes=True, guard=True)
        page = (await h.http.get("/dashboard")).text
        assert "confirm before write" in page
        at = (await h.oauth())["access_token"]
        args = {"name": "New", "parent_id": 0}
        d = await h.call("cvcue_create_location", args, auth=at)
        assert d["status"] == "confirm_required"
        g = d["data"]
        assert g["target"].startswith("connection 'HQ'")
        assert g["request"]["body"]["children"][0]["name"] == "New"
        # a different request can't reuse the token
        other = {**args, "name": "Other", "confirm_token": g["confirm_token"]}
        d = await h.call("cvcue_create_location", other, auth=at)
        assert d["status"] == "confirm_required"
        assert "doesn't match" in d["message"]
        # a tampered token fails
        bad = g["confirm_token"][:-2] + ("00" if not g["confirm_token"].endswith("00") else "11")
        d = await h.call("cvcue_create_location", {**args, "confirm_token": bad}, auth=at)
        assert d["status"] == "confirm_required"
        # the identical call with the token runs
        assert writes_sent == []
        d = await h.call("cvcue_create_location", {**args, "confirm_token": g["confirm_token"]}, auth=at)
        assert d["status"] == "ok"
        assert d["data"]["id"] == 9
        assert writes_sent == ["POST /locations"]
        # api_execute writes are guarded too; GETs are not
        d = await h.call("cvcue_api_write", {"method": "DELETE", "path": "/locations", "body": {"id": 9}}, auth=at)
        assert d["status"] == "confirm_required"
        assert d["data"]["request"]["method"] == "DELETE"
        assert (await h.call("cvcue_api_read", {"path": "/system/version"}, auth=at))["status"] == "ok"
        # a token minted for one connection doesn't work on another
        await h.add_connection("Lab", "K2", writes=True, guard=True)
        await h.call("cvcue_use_connection", {"name": "Lab"}, auth=at)
        d = await h.call("cvcue_create_location", {**args, "confirm_token": g["confirm_token"]}, auth=at)
        assert d["status"] == "confirm_required"
        assert "'Lab'" in d["data"]["target"]
        # turning the guard off on the dashboard lets writes through directly
        page = (await h.http.get("/dashboard")).text
        for cid in re.findall(r"/connections/(c_[^/]+)/guard", page):
            await h.http.post(f"/connections/{cid}/guard", data={"csrf": h.csrf(page), "on": "0"})
        assert "writes run without asking" in (await h.http.get("/dashboard")).text
        d = await h.call("cvcue_create_location", args, auth=at)
        assert d["status"] == "ok"


async def test_write_guard_expiry(monkeypatch: pytest.MonkeyPatch) -> None:
    async with Hosted(settings(allow_writes=True)) as h:
        hb = {"X-CVCUE-Base-URL": BASE, "X-CVCUE-Enable-Writes": "true", "X-CVCUE-Write-Guard": "true"}
        reboot = {"mac_addresses": ["aa-bb-cc-dd-ee-ff"], "confirm": True}
        d = await h.call("cvcue_reboot_aps", reboot, auth="K:v", **hb)
        g = d["data"]
        assert g["request"]["body"] == ["AA:BB:CC:DD:EE:FF"]
        assert g["target"] == "raw API key K"
        real = write_guard.time.time
        monkeypatch.setattr(write_guard.time, "time", lambda: real() + write_guard.GUARD_TTL + 5)
        d = await h.call("cvcue_reboot_aps", {"mac_addresses": ["aa-bb-cc-dd-ee-ff"], "confirm": True,
                                              "confirm_token": g["confirm_token"]}, auth="K:v", **hb)
        assert d["status"] == "confirm_required"
        assert "expired" in d["message"]
        # without the header, raw-key writes aren't guarded
        hb.pop("X-CVCUE-Write-Guard")
        d = await h.call("cvcue_reboot_aps", reboot, auth="K:v", **hb)
        assert d["status"] == "ok"


async def test_endpoint_notes_and_caveats() -> None:
    async with Hosted(settings()) as h:
        await h.dev_login("ada@example.com")
        await h.add_connection("Ada", "KA")
        ada = (await h.oauth())["access_token"]
        sch = {"path": "/manageddevices/aps", "method": "GET"}
        d = await h.call("cvcue_api_schema", sch, auth=ada)
        assert any("0-based" in c for c in d["data"]["caveats"])
        assert d["data"]["your_notes"] == []
        d = await h.call("cvcue_save_endpoint_note", {**sch, "note": "x"}, auth=ada)
        assert d["status"] == "error"
        assert "characters" in d["message"]
        nope = {"method": "GET", "path": "/nope", "note": "hello there"}
        d = await h.call("cvcue_save_endpoint_note", nope, auth=ada)
        assert d["status"] == "error"
        assert "not in the API spec" in d["message"]
        d = await h.call("cvcue_save_endpoint_note", {**sch, "note": "Sort with  sortby=name only."}, auth=ada)
        assert d["status"] == "ok"
        note_id = d["data"]["id"]
        d = await h.call("cvcue_save_endpoint_note", {**sch, "note": "sort with sortby=name ONLY."}, auth=ada)
        assert d["data"]["duplicate"]
        d = await h.call("cvcue_api_schema", sch, auth=ada)
        assert d["data"]["your_notes"] == [{"id": note_id, "note": "Sort with sortby=name only."}]
        for i in range(9):
            await h.call("cvcue_save_endpoint_note", {**sch, "note": f"note number {i}"}, auth=ada)
        d = await h.call("cvcue_save_endpoint_note", {**sch, "note": "one too many"}, auth=ada)
        assert d["status"] == "error"
        assert "already has 10" in d["message"]
        # another user sees none of them and can't delete them
        h.http.cookies.clear()
        await h.dev_login("bob@example.com")
        await h.add_connection("Bob", "KB")
        bob = (await h.oauth())["access_token"]
        assert (await h.call("cvcue_api_schema", sch, auth=bob))["data"]["your_notes"] == []
        assert (await h.call("cvcue_delete_endpoint_note", {"note_id": note_id}, auth=bob))["status"] == "error"
        assert (await h.call("cvcue_delete_endpoint_note", {"note_id": note_id}, auth=ada))["status"] == "ok"
        assert len((await h.call("cvcue_api_schema", sch, auth=ada))["data"]["your_notes"]) == 9
        # raw keys have no account to store notes in
        d = await h.call("cvcue_save_endpoint_note", {**sch, "note": "hello there"}, auth="K:v",
                         **{"X-CVCUE-Base-URL": BASE})
        assert d["status"] == "error"
        assert "sign in" in d["message"]


async def test_disconnect_all_and_faq() -> None:
    async with Hosted(settings()) as h:
        assert "confirm-before-write" in (await h.http.get("/faq")).text.lower()
        await h.dev_login()
        await h.add_connection()
        a, b = await h.oauth(), await h.oauth()
        page = (await h.http.get("/dashboard")).text
        assert "Disconnect all apps" in page
        r = await h.http.post("/grants/revoke-all", data={"csrf": h.csrf(page)})
        assert r.status_code == 303
        for tok in (a, b):
            auth = {"Authorization": "Bearer " + tok["access_token"]}
            r = await h.http.post("/mcp", json={}, headers={**MCP_HEADERS, **auth})
            assert r.status_code == 401
        assert "Disconnected every app" in (await h.http.get("/dashboard")).text


async def test_registration_rate_limit() -> None:
    async with Hosted(settings()) as h:
        reg = {"client_name": "x", "redirect_uris": ["https://claude.ai/cb"], "token_endpoint_auth_method": "none"}
        codes = [(await h.http.post("/register", json=reg, headers={"Fly-Client-IP": "1.2.3.4"})).status_code
                 for _ in range(6)]
        assert codes == [201] * 5 + [429]
        r = await h.http.post("/register", json=reg, headers={"Fly-Client-IP": "5.6.7.8"})
        assert r.status_code == 201


def test_cipher_per_record_keys_and_v1_upgrade() -> None:
    key = Cipher.generate_key()
    c = Cipher(key)
    a, b = c.encrypt("same", "u:c"), c.encrypt("same", "u:c")
    assert a[0] == 2
    assert a[1:17] != b[1:17]
    assert c.decrypt(a, "u:c") == "same"
    with pytest.raises(InvalidTag):
        c.decrypt(a, "u:other")
    db = Database(":memory:")
    store = SqliteConnections(db, c)
    u = SqliteUsers(db).upsert("g1", "a@example.com", None)
    conn = store.add(u.id, name="HQ", key_id="K", key_value="secret-v")
    # simulate a v1 record (encrypted directly with the master key)
    nonce = os.urandom(12)
    v1 = nonce + AESGCM(base64.urlsafe_b64decode(key + "=")).encrypt(nonce, b"secret-v", f"{u.id}:{conn.id}".encode())
    db.execute("UPDATE connections SET key_value_enc = ? WHERE id = ?", (v1, conn.id))
    assert store.key_value(conn) == "secret-v"
    assert store.upgrade_encryption() == 1
    assert store.upgrade_encryption() == 0
    blob = db.query("SELECT key_value_enc FROM connections")[0]["key_value_enc"]
    assert blob[0] == 2
    assert store.key_value(conn) == "secret-v"
    assert conn.write_guard is True


async def test_pool_keeps_clients_open_while_requests_use_them() -> None:
    def key(n: int) -> CvcueCredentials:
        return CvcueCredentials(base_url=BASE, key_id=f"K{n}", key_value="v")

    pool = ClientPool(2, new_client=partial(CvcueClient, transport=httpx.MockTransport(upstream)))
    busy = await pool.get(key(1), tag="c1")
    await busy.get("/system/version")
    pool.forget_connection("c1")                      # e.g. writes toggled on the dashboard
    await asyncio.sleep(0)
    assert await busy.get("/system/version")
    again = await pool.get(key(1), tag="c1")
    assert again is not busy                          # retired clients aren't handed out again
    pool.release(busy)
    await asyncio.sleep(0.01)
    with pytest.raises(RuntimeError, match="not started"):
        await busy.get("/system/version")             # closed once its last request ended

    await again.get("/system/version")
    pool.release(again)
    for n in range(2, 6):                             # keys that never signed in are evicted first
        pool.release(await pool.get(key(n)))
    assert await pool.get(key(1)) is again
    await pool.close()


async def test_requests_release_their_client() -> None:
    async with Hosted(settings()) as h:
        await h.call("cvcue_server_info", auth="K1:v", **{"X-CVCUE-Base-URL": BASE})
        assert len(h.app.state.pool) == 1
        assert h.app.state.pool.in_use == 0


async def test_unreadable_key_does_not_stop_the_server() -> None:
    async with Hosted(settings()) as h:
        await h.dev_login()
        await h.add_connection()
        tok = await h.oauth()
        h.app.state.db.execute("UPDATE connections SET key_value_enc = zeroblob(60)")
        assert h.app.state.connections.upgrade_encryption() == 0
        d = await h.call("cvcue_server_info", auth=tok["access_token"])
        assert "can't be decrypted" in d["message"]
        cid = h.app.state.db.query("SELECT id FROM connections")[0]["id"]
        page = (await h.http.get("/dashboard")).text
        await h.http.post(f"/connections/{cid}/test", data={"csrf": h.csrf(page)})
        assert "can&#x27;t be decrypted" in (await h.http.get("/dashboard")).text
