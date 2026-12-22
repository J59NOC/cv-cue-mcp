import asyncio
import json
from typing import Any

import httpx
import pytest

from cvcue_mcp.domain.tenancy.credentials import CvcueCredentials
from cvcue_mcp.infrastructure.cvcue.client import CvcueAPIError, CvcueAuthError, CvcueClient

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
        with pytest.raises(CvcueAuthError):
            await c.get("/x")


async def test_api_error_raised() -> None:
    async with CvcueClient(creds(), transport=httpx.MockTransport(FakeServer())) as c:
        with pytest.raises(CvcueAPIError) as ei:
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
        with pytest.raises(CvcueAPIError):
            await c.post("/manageddevices/aps/reboot", json=["AA:BB:CC:DD:EE:FF"])
        with pytest.raises(CvcueAPIError):
            await c.get("/a")
    assert hits == {"POST": 1, "GET": 3}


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


async def test_session_expiring_during_retries_still_gets_its_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("cvcue_mcp.infrastructure.cvcue.client._RETRY_BACKOFF", [0, 0, 0])
    statuses = [500, 500, 401, 200]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/session"):
            return httpx.Response(201, json={})
        return httpx.Response(statuses.pop(0), json={"ok": True})

    async with CvcueClient(creds(), transport=httpx.MockTransport(handler)) as c:
        assert await c.get("/x") == {"ok": True}
