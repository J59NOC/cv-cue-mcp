import asyncio
import json
from typing import Any

import httpx
import pytest

from cvcue_mcp.domain.errors import GatewayAuthError, GatewayError, GatewayUnavailableError
from cvcue_mcp.domain.tenancy.credentials import CvcueCredentials
from cvcue_mcp.infrastructure.cvcue.client import CvcueClient

BASE = "https://awm.example.com/wifi/api"


def creds(**kw: Any) -> CvcueCredentials:
    return CvcueCredentials(base_url=kw.pop("base_url", BASE), key_id="K", key_value="V", **kw)


class FakeServer:
    """Minimal CV-CUE emulation: POST /session sets a cookie, other calls require it."""

    def __init__(self, expire_after: int | None = None) -> None:
        self.logins = 0
        self.calls = []
        self.expire_after = expire_after
        self.served = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path, dict(request.url.params)))
        if request.url.path == "/wifi/api/session" and request.method == "POST":
            body = json.loads(request.content)
            if body.get("keyValue") != "V":
                return httpx.Response(401, json={"errors": [{"errorCode": "BAD"}]})
            self.logins += 1
            return httpx.Response(
                201, json={"loginId": "K"}, headers={"Set-Cookie": f"JSESSIONID=s{self.logins}; Path=/"},
            )
        if "JSESSIONID" not in request.headers.get("cookie", ""):
            return httpx.Response(401)
        if self.expire_after is not None and self.served >= self.expire_after:
            self.expire_after = None
            return httpx.Response(401)
        self.served += 1
        if request.url.path.endswith("/boom"):
            return httpx.Response(400, json={"errors": [{"errorCode": "INVALID"}]})
        return httpx.Response(200, json={"path": request.url.path, "version": request.headers.get("Version")})


async def test_login_cookie_and_params() -> None:
    srv = FakeServer()
    async with CvcueClient(creds(cid="ATN1"), transport=httpx.MockTransport(srv)) as c:
        data = await c.get("/manageddevices/aps", params={"active": True, "name": ["a", "b"], "x": None})
        assert data["path"] == "/wifi/api/manageddevices/aps"
    assert srv.logins == 1
    _method, _path, params = srv.calls[1]
    assert params["active"] == "true"
    assert params["CID"] == "ATN1"
    assert "x" not in params
    assert srv.calls[-1][:2] == ("DELETE", "/wifi/api/session")   # logout on exit


async def test_relogin_on_401() -> None:
    srv = FakeServer(expire_after=1)
    async with CvcueClient(creds(), transport=httpx.MockTransport(srv)) as c:
        await c.get("/a")
        await c.get("/b")        # gets 401 once, re-logs in, succeeds
    assert srv.logins == 2


async def test_version_header() -> None:
    async with CvcueClient(creds(), transport=httpx.MockTransport(FakeServer())) as c:
        assert (await c.get("/x", version=12))["version"] == "12"
        assert (await c.get("/x"))["version"] is None


async def test_bad_credentials() -> None:
    bad = CvcueCredentials(base_url=BASE, key_id="K", key_value="nope")
    async with CvcueClient(bad, transport=httpx.MockTransport(FakeServer())) as c:
        with pytest.raises(GatewayAuthError):
            await c.get("/x")


async def test_api_error_raised() -> None:
    async with CvcueClient(creds(), transport=httpx.MockTransport(FakeServer())) as c:
        with pytest.raises(GatewayError) as ei:
            await c.get("/boom")
        assert ei.value.status == 400


async def test_launchpad_discovery() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "launchpad.wifi.arista.com":
            if path.endswith("/services"):
                return httpx.Response(200, json={"data": {"customerServices": [
                    {"service": {"service_type_id": 3, "service_url": "https://agm.example.com"}},
                    {"service": {"service_type_id": 2, "service_url": "https://awm9.example.com"}},
                ]}})
            return httpx.Response(200, json={})
        if path == "/wifi/api/session" and request.method == "POST":
            return httpx.Response(201, json={}, headers={"Set-Cookie": "JSESSIONID=z; Path=/"})
        return httpx.Response(200, json={"host": host})

    c = CvcueClient(creds(base_url=""), transport=httpx.MockTransport(handler))
    async with c:
        assert (await c.get("/x"))["host"] == "awm9.example.com"
        assert c.base_url == "https://awm9.example.com/wifi/api"


async def test_post_not_retried_on_5xx_but_get_is(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("cvcue_mcp.infrastructure.cvcue.client._RETRY_BACKOFF", [0, 0, 0])
    hits = {"GET": 0, "POST": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/session"):
            return httpx.Response(201, json={}, headers={"Set-Cookie": "JSESSIONID=s; Path=/"})
        hits[request.method] += 1
        return httpx.Response(503)

    async with CvcueClient(creds(), transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(GatewayError):
            await c.request("POST", "/manageddevices/aps/reboot", json=["AA:BB:CC:DD:EE:FF"])
        with pytest.raises(GatewayError):
            await c.get("/a")
    assert hits == {"POST": 1, "GET": 3}


def redirecting(redirected: str, status: int, calls: list[tuple[str, str]]) -> httpx.MockTransport:
    """CV-CUE redirecting one path to an HTML sign-in page."""
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/login":
            return httpx.Response(200, text="<html>Sign in</html>")
        if request.url.path.endswith(redirected):
            return httpx.Response(status, headers={"Location": "/login?ticket=s3cret"})
        return httpx.Response(200, json={"ok": True})
    return httpx.MockTransport(handler)


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_a_redirected_write_is_an_error(method: str, status: int) -> None:
    calls = []
    async with CvcueClient(creds(), transport=redirecting("/reboot", status, calls)) as c:
        with pytest.raises(GatewayError, match="check before trying again") as ei:
            await c.request(method, "/reboot", json={})
        assert ei.value.status == status
        assert "https://awm.example.com/login" in str(ei.value)
        assert "s3cret" not in str(ei.value)
    assert calls.count((method, "/wifi/api/reboot")) == 1
    assert ("GET", "/login") not in calls


async def test_a_redirected_read_is_still_followed() -> None:
    async with CvcueClient(creds(), transport=redirecting("/moved", 302, [])) as c:
        assert await c.get("/moved") == "<html>Sign in</html>"


async def test_a_redirected_login_is_not_a_session() -> None:
    calls = []
    async with CvcueClient(creds(), transport=redirecting("/session", 302, calls)) as c:
        with pytest.raises(GatewayUnavailableError, match="redirected"):
            await c.get("/x")
        assert not c.logged_in
        assert not c.auth_failed
    assert calls == [("POST", "/wifi/api/session")]


async def test_concurrent_401s_trigger_one_relogin() -> None:
    """Parallel requests that all hit an expired session share a single re-login."""
    state = {"logins": 0, "valid": None}

    async def srv(request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0)            # let the other requests interleave
        if request.url.path == "/wifi/api/session" and request.method == "POST":
            state["logins"] += 1
            state["valid"] = f"s{state['logins']}"
            return httpx.Response(201, json={}, headers={"Set-Cookie": f"JSESSIONID={state['valid']}; Path=/"})
        if f"JSESSIONID={state['valid']}" not in request.headers.get("cookie", ""):
            return httpx.Response(401)
        return httpx.Response(200, json={"ok": True})

    async with CvcueClient(creds(), transport=httpx.MockTransport(srv)) as c:
        await c.get("/warmup")
        state["valid"] = "expired"        # the server drops the session
        results = await asyncio.gather(*(c.get(f"/r{i}") for i in range(5)))
    assert all(r == {"ok": True} for r in results)
    assert state["logins"] == 2


@pytest.mark.parametrize(("cid", "urls", "expected"), [
    ("", ["https://a.example.com"], ("a.example.com", None)),
    ("", ["https://a.example.com?CID=77"], ("a.example.com", "77")),
    ("88", ["https://a.example.com?CID=77", "https://b.example.com/?CID=88"], ("b.example.com", "88")),
    ("99", ["https://a.example.com"], ("a.example.com", "99")),
    ("99", ["https://a.example.com?CID=77", "https://b.example.com"], ("b.example.com", "99")),
])
async def test_launchpad_service_url_with_customer_id(cid: str, urls: list[str], expected: tuple) -> None:
    login_types = {}

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if request.method == "POST":
            login_types[host] = json.loads(request.content)["type"]
        if request.url.path.endswith("/services"):
            return httpx.Response(200, json={"data": {"customerServices": [
                {"service": {"service_type_id": 2, "service_url": u}} for u in urls]}})
        return httpx.Response(200, json={
            "host": host, "path": request.url.path, "cid": request.url.params.get("CID")})

    async with CvcueClient(creds(base_url="", cid=cid), transport=httpx.MockTransport(handler)) as c:
        assert await c.get("/x") == {"host": expected[0], "path": "/wifi/api/x", "cid": expected[1]}
    assert login_types == {"launchpad.wifi.arista.com": "apiKeyCredentials", expected[0]: "apikeycredentials"}


async def test_another_customers_server_is_never_used() -> None:
    urls = ["a.example.com?CID=77"]
    async with CvcueClient(creds(base_url="", cid="99"), transport=launchpad({}, [], urls)) as c:
        with pytest.raises(GatewayAuthError, match="customer 99, only for 77"):
            await c.get("/x")
        assert not c.base_url


async def test_launchpad_answering_with_html_is_an_outage() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, text="<html>Maintenance</html>"))
    async with CvcueClient(creds(base_url=""), transport=transport) as c:
        with pytest.raises(GatewayUnavailableError, match="Launchpad lookup failed"):
            await c.get("/x")
        assert not c.auth_failed


async def test_session_expiring_during_retries_still_gets_its_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("cvcue_mcp.infrastructure.cvcue.client._RETRY_BACKOFF", [0, 0, 0])
    statuses = [500, 500, 401, 200]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/session"):
            return httpx.Response(201, json={})
        return httpx.Response(statuses.pop(0), json={"ok": True})

    async with CvcueClient(creds(), transport=httpx.MockTransport(handler)) as c:
        assert await c.get("/x") == {"ok": True}


def launchpad(statuses: dict[str, int], types: list[str], urls: list[str]) -> httpx.MockTransport:
    """Launchpad answering each login type with the given status, listing urls[0]; CV-CUE at *.example.com."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host != "launchpad.wifi.arista.com":
            if request.url.host.startswith("down"):
                raise httpx.ConnectError("no route")
            return httpx.Response(200, json={"host": request.url.host})
        if request.method == "POST":
            types.append(json.loads(request.content)["type"])
            return httpx.Response(statuses.get(types[-1], 200), json={})
        return httpx.Response(200, json={"data": {"customerServices": [
            {"service": {"service_type_id": 2, "service_url": f"https://{urls[0]}"}}]}})
    return httpx.MockTransport(handler)


@pytest.mark.parametrize("status", [400, 401, 403, 422])
async def test_launchpad_login_falls_back_to_the_other_type_spelling(status: int) -> None:
    types = []
    transport = launchpad({"apiKeyCredentials": status}, types, ["a.example.com"])
    async with CvcueClient(creds(base_url=""), transport=transport) as c:
        assert await c.get("/x") == {"host": "a.example.com"}
    assert types == ["apiKeyCredentials", "apikeycredentials"]


async def test_launchpad_refusing_both_spellings_is_a_rejected_key() -> None:
    types = []
    transport = launchpad({"apiKeyCredentials": 401, "apikeycredentials": 400}, types, ["a.example.com"])
    async with CvcueClient(creds(base_url=""), transport=transport) as c:
        with pytest.raises(GatewayAuthError, match="HTTP 401, then 400"):
            await c.get("/x")
        assert c.auth_failed
    assert len(types) == 2


async def test_launchpad_outage_is_not_retried_with_the_other_spelling() -> None:
    types = []
    async with CvcueClient(creds(base_url=""),
                           transport=launchpad({"apiKeyCredentials": 503}, types, ["a.example.com"])) as c:
        with pytest.raises(GatewayUnavailableError):
            await c.get("/x")
        assert not c.auth_failed
    assert types == ["apiKeyCredentials"]


async def test_unreachable_discovered_server_is_looked_up_again() -> None:
    urls = ["down.example.com"]
    async with CvcueClient(creds(base_url=""), transport=launchpad({}, [], urls)) as c:
        with pytest.raises(GatewayUnavailableError, match="Cannot reach"):
            await c.get("/x")
        assert not c.auth_failed
        urls[0] = "b.example.com"
        assert await c.get("/x") == {"host": "b.example.com"}


@pytest.mark.parametrize(("status", "rejected"), [(503, False), (429, False), (401, True), (404, True)])
async def test_only_a_refused_login_marks_the_credentials_as_failed(status: int, rejected: object) -> None:
    logins = [200, status, 200]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/session") and request.method == "POST":
            return httpx.Response(logins.pop(0), json={})
        return httpx.Response(401 if len(logins) == 2 else 200, json={"ok": True})

    async with CvcueClient(creds(), transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(GatewayAuthError if rejected else GatewayUnavailableError):
            await c.get("/x")                     # the session expired, and logging in again fails
        assert c.auth_failed is rejected
        assert await c.get("/x") == {"ok": True}


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize(("outcome", "sends"), [
    (httpx.ReadTimeout("no answer"), 1), (504, 1), (httpx.ConnectError("no route"), 3), (429, 3),
])
async def test_a_write_is_only_resent_if_it_was_not_carried_out(
        monkeypatch: pytest.MonkeyPatch, method: str, outcome: object, sends: int) -> None:
    monkeypatch.setattr("cvcue_mcp.infrastructure.cvcue.client._RETRY_BACKOFF", [0, 0, 0])
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/session"):
            return httpx.Response(201, json={})
        sent.append(request.method)
        if isinstance(outcome, Exception):
            raise outcome
        return httpx.Response(outcome)

    async with CvcueClient(creds(), transport=httpx.MockTransport(handler)) as c:
        with pytest.raises(GatewayError) as ei:
            await c.request(method, "/x", json={})
    assert sent == [method] * sends
    assert ("may still have been carried out" in str(ei.value)) is (sends == 1)
