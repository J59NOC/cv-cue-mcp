import json
from pathlib import Path

import httpx
import pytest
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session

from cvcue_mcp.application import paging
from cvcue_mcp.bootstrap.local import create_server
from cvcue_mcp.config.local import ServerConfig
from cvcue_mcp.domain.network import locations, timestamps
from cvcue_mcp.domain.network.mac import MacAddress
from cvcue_mcp.domain.tenancy.credentials import CvcueCredentials
from cvcue_mcp.infrastructure.cvcue.client import CvcueClient

BASE = "https://awm.example.com/wifi/api"

TREE = {
    "rootLocationId": {"type": "locallocationid", "id": 0},
    "locations": {
        '{"type":"locallocationid","id":0}': {"type": "folderlocation", "name": "Root", "parentId": None},
        '{"type":"locallocationid","id":5}': {
            "type": "folderlocation", "name": "HQ", "parentId": {"type": "locallocationid", "id": 0}},
        '{"type":"locallocationid","id":7}': {
            "type": "floorlocation", "name": "Floor 1", "parentId": {"type": "locallocationid", "id": 5}},
    },
}


def handler(request: httpx.Request) -> httpx.Response:
    p = request.url.path.removeprefix("/wifi/api")
    if p == "/session" and request.method == "POST":
        return httpx.Response(201, json={}, headers={"Set-Cookie": "JSESSIONID=t; Path=/"})
    if p == "/locations/tree":
        return httpx.Response(200, json=TREE)
    if p == "/manageddevices/aps":
        aps = [
            {"name": "ap1", "macaddress": "00:11:74:00:00:01", "active": True, "model": "C-360",
             "softwareVersion": "18.0", "assocCount": 12, "locationId": {"type": "locallocationid", "id": 7}},
            {"name": "ap2", "macaddress": "00:11:74:00:00:02", "active": False, "model": "C-360",
             "softwareVersion": "17.0", "assocCount": 0, "lowPowerSupply": True},
        ]
        return httpx.Response(200, json={"totalCount": 2, "managedDevices": aps})
    if p == "/manageddevices/aps/reboot":
        return httpx.Response(200, json={"rebooted": json.loads(request.content)})
    return httpx.Response(200, json={})




async def call(mcp: FastMCP, name: str, args: dict | None = None) -> dict:
    async with create_connected_server_and_client_session(mcp) as s:
        r = await s.call_tool(name, args or {})
        return json.loads(r.content[0].text)


@pytest.fixture
def mock_client(monkeypatch: pytest.MonkeyPatch) -> None:
    orig = CvcueClient.__init__

    def patched(self: CvcueClient, creds: CvcueCredentials) -> None:
        orig(self, creds, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(CvcueClient, "__init__", patched)


def test_flatten_tree() -> None:
    rows = {r["id"]: r for r in locations.flatten_tree(TREE)}
    assert rows[7]["path"] == "Root / HQ / Floor 1"
    assert rows[7]["parentId"] == 5


def test_shared_helpers() -> None:
    assert MacAddress.normalize("0011.7400.00aa") == "00:11:74:00:00:AA"
    assert paging.rows_of({"clientEvents": [1, 2]}) == [1, 2]
    assert paging.total_of({"totalCount": 9}, 0) == 9
    assert timestamps.iso(0) == 0


async def test_tool_count_and_names() -> None:
    mcp = create_server(ServerConfig(credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V")))
    names = {t.name for t in await mcp.list_tools()}
    assert len(names) >= 30
    assert all(n.startswith("cvcue_") for n in names)


@pytest.mark.usefixtures("mock_client")
async def test_ap_health_summary() -> None:
    d = await call(create_server(ServerConfig(
        credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V"))), "cvcue_ap_health_summary")
    assert d["ok"]
    data = d["data"]
    assert data["total"] == 2
    assert data["online"] == 1
    assert data["offline"] == 1
    assert data["clients_associated"] == 12
    assert data["aps_with_problems"][0]["name"] == "ap2"


@pytest.mark.usefixtures("mock_client")
async def test_writes_disabled_blocks_reboot() -> None:
    mcp = create_server(ServerConfig(credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V")))
    d = await call(mcp, "cvcue_reboot_aps", {"mac_addresses": ["00:11:74:00:00:01"], "confirm": True})
    assert not d["ok"]
    assert "CVCUE_ENABLE_WRITES" in d["message"]
    d = await call(mcp, "cvcue_api_execute", {"method": "DELETE", "path": "/locations"})
    assert not d["ok"]
    assert "CVCUE_ENABLE_WRITES" in d["message"]


@pytest.mark.usefixtures("mock_client")
async def test_reboot_requires_confirm() -> None:
    mcp = create_server(ServerConfig(
        credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V"), enable_writes=True))
    d = await call(mcp, "cvcue_reboot_aps", {"mac_addresses": ["001174000001"]})
    assert not d["ok"]
    assert "confirm" in d["message"]
    d = await call(mcp, "cvcue_reboot_aps", {"mac_addresses": ["001174000001"], "confirm": True})
    assert d["ok"]
    assert d["data"]["rebooted"] == ["00:11:74:00:00:01"]


async def test_spec_discovery_tools() -> None:
    mcp = create_server(ServerConfig(credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V")))
    d = await call(mcp, "cvcue_api_modules")
    assert d["ok"]
    assert d["data"]["total_operations"] >= 600
    d = await call(mcp, "cvcue_api_search", {"keyword": "reboot", "method_filter": "POST"})
    assert any(r["path"] == "/manageddevices/aps/reboot" for r in d["data"]["results"])
    d = await call(mcp, "cvcue_api_schema", {"path": "/clients", "method": "GET", "ref_depth": 1})
    assert d["ok"]
    assert any(p["name"] == "macaddress" for p in d["data"]["parameters"])
    d = await call(mcp, "cvcue_api_schema", {"path": "/nope", "method": "GET"})
    assert not d["ok"]


@pytest.mark.usefixtures("mock_client")
async def test_execute_requires_path_params() -> None:
    mcp = create_server(ServerConfig(credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V")))
    d = await call(mcp, "cvcue_api_execute", {"method": "GET", "path": "/clients/{macaddress}/snapshots"})
    assert not d["ok"]
    assert "path_params" in d["message"]


async def test_prompts_listed_and_rendered() -> None:
    mcp = create_server(ServerConfig(credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V")))
    async with create_connected_server_and_client_session(mcp) as s:
        prompts = (await s.list_prompts()).prompts
        assert len(prompts) == 6
        assert all(p.title for p in prompts)
        r = await s.get_prompt("cvcue_client_deep_dive", {"mac": "aa:bb:cc:dd:ee:ff", "hours": "6"})
        text = r.messages[0].content.text
        assert "aa:bb:cc:dd:ee:ff" in text
        assert "6 hours" in text
        assert "read-only" in text
        r = await s.get_prompt("cvcue_rf_health_review", {"location": "HQ"})
        assert '"HQ"' in r.messages[0].content.text


@pytest.mark.usefixtures("mock_client")
async def test_local_write_guard_and_file_notes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("CVCUE_WRITE_GUARD", "true")
    monkeypatch.setenv("CVCUE_NOTES_PATH", str(tmp_path / "notes.json"))
    mcp = create_server(ServerConfig(credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V"),
                                     enable_writes=True))
    args = {"mac_addresses": ["00:11:74:00:00:01"], "confirm": True}
    d = await call(mcp, "cvcue_reboot_aps", args)
    assert d["message"].startswith("confirm_required")
    d = await call(mcp, "cvcue_reboot_aps", {**args, "confirm_token": d["data"]["guard"]["confirm_token"]})
    assert d["ok"]
    assert d["data"]["rebooted"] == ["00:11:74:00:00:01"]
    d = await call(mcp, "cvcue_save_endpoint_note",
                   {"method": "get", "path": "/manageddevices/aps", "note": "active=true filters to online APs"})
    assert d["ok"]
    assert (tmp_path / "notes.json").exists()
    d = await call(mcp, "cvcue_api_schema", {"path": "/manageddevices/aps"})
    assert d["data"]["your_notes"][0]["note"].startswith("active=true")


def test_find_created_nested_under_non_root_parent() -> None:
    def lid(n: int) -> dict:
        return {"type": "locallocationid", "id": n}

    echo = {"type": "folderlocation", "id": lid(0), "children": [
        {"type": "folderlocation", "id": lid(3), "name": "HQ", "children": [
            {"type": "floorlocation", "id": lid(7), "name": "F1"},
            {"type": "floorlocation", "id": lid(9), "name": "F1"},
        ]},
        {"type": "floorlocation", "id": lid(4), "name": "F1"},
    ]}
    assert locations.find_created(echo, 3, "F1", "floorlocation")["id"] == lid(9)
    assert locations.find_created(echo, 0, "F1", "floorlocation")["id"] == lid(4)
    assert locations.find_created(echo, 3, "F2", "floorlocation") is None


def test_mac_helpers() -> None:
    assert MacAddress.is_valid("aa-bb-cc-dd-ee-ff")
    assert MacAddress.is_valid("AABB.CCDD.EEFF")
    assert not MacAddress.is_valid("Building1AP2")         # 12 alphanumerics, not hex
    assert MacAddress.parse("aabbccddeeff") == "AA:BB:CC:DD:EE:FF"
    with pytest.raises(ValueError, match="not a MAC"):
        MacAddress.parse("../../session")


def test_rows_of_radios_key() -> None:
    assert paging.rows_of({"totalCount": 1, "managedWifiRadios": [{"radioId": 1}]}) == [{"radioId": 1}]


@pytest.mark.usefixtures("mock_client")
async def test_path_tools_reject_non_mac() -> None:
    mcp = create_server(ServerConfig(
        credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V"), enable_writes=True))
    d = await call(mcp, "cvcue_client_association_history", {"mac_address": "x/../../session"})
    assert not d["ok"]
    assert "not a MAC" in d["message"]
    d = await call(mcp, "cvcue_reboot_aps", {"mac_addresses": [], "confirm": True})
    assert not d["ok"]
    assert "at least one" in d["message"]


@pytest.mark.usefixtures("mock_client")
async def test_execute_validates_method_and_path() -> None:
    mcp = create_server(ServerConfig(credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V")))
    d = await call(mcp, "cvcue_api_execute", {"method": "TRACE", "path": "/system/version"})
    assert not d["ok"]
    assert "Unsupported" in d["message"]
    d = await call(mcp, "cvcue_api_execute", {"method": "GET", "path": "/locations/../session"})
    assert not d["ok"]
    assert "Invalid API path" in d["message"]
    d = await call(mcp, "cvcue_api_execute", {"method": "get", "path": "/clients/{macaddress}/snapshots",
                                              "path_params": {"macaddress": "AA:BB/../x"}})
    assert d["ok"]
    assert d["message"] == "GET /clients/AA:BB%2F..%2Fx/snapshots → OK"


@pytest.mark.usefixtures("mock_client")
async def test_offline_ap_location_flattened() -> None:
    d = await call(create_server(ServerConfig(
        credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V"))), "cvcue_ap_health_summary")
    assert all(not isinstance(a.get("locationId"), dict) for a in d["data"]["offline_aps"])


async def test_client_health_excludes_overheard_devices(monkeypatch: pytest.MonkeyPatch) -> None:
    def h(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/session"):
            return httpx.Response(201, json={})
        mine = {"macAddress": "AA:00:00:00:00:01", "group": "AUTHORIZED",
                "radio": {"assocManagedDeviceBoxId": 7, "ssid": "Corp", "signalStrength": -55}}
        neighbour = {"macAddress": "AA:00:00:00:00:02", "group": "EXTERNAL",
                     "radio": {"assocManagedDeviceBoxId": 0, "ssid": "", "signalStrength": -5000},
                     "bestSignalStrength": -91}
        return httpx.Response(200, json={"totalCount": 2, "clientList": [mine, neighbour]})

    orig = CvcueClient.__init__
    monkeypatch.setattr(CvcueClient, "__init__",
                        lambda self, creds: orig(self, creds, transport=httpx.MockTransport(h)))
    d = await call(create_server(ServerConfig(
        credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V"))), "cvcue_client_health_summary")
    data = d["data"]
    assert data["connected_clients"] == 1
    assert data["detected_not_connected"] == 1
    assert data["detected_by_group"] == {"EXTERNAL": 1}
    assert data["by_ssid"] == {"Corp": 1}
    assert data["by_signal"] == {"excellent (>= -60 dBm)": 1}


@pytest.mark.usefixtures("mock_client")
@pytest.mark.parametrize("path", ["/things?ids=5", "/things#x"])
async def test_execute_rejects_a_query_string_in_the_path(path: str) -> None:
    mcp = create_server(ServerConfig(
        credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V"), enable_writes=True))
    d = await call(mcp, "cvcue_api_execute", {"method": "DELETE", "path": path})
    assert not d["ok"]
    assert "query_params" in d["message"]


@pytest.mark.usefixtures("mock_client")
async def test_http_sessions_share_the_client() -> None:
    """Over HTTP every MCP session enters the lifespan; one ending must not break the others."""
    mcp = create_server(ServerConfig(credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V")))
    async with create_connected_server_and_client_session(mcp) as first:
        assert (await call(mcp, "cvcue_list_locations"))["ok"]          # a second session, now closed
        r = await first.call_tool("cvcue_list_locations", {})
        assert json.loads(r.content[0].text)["ok"]
    assert (await call(mcp, "cvcue_list_locations"))["ok"]              # and a new one after the last ended


@pytest.mark.parametrize(("host", "status"), [("127.0.0.1", 421), ("0.0.0.0", 200)])  # noqa: S104 - what's tested
async def test_http_host_decides_which_host_headers_are_accepted(host: str, status: int) -> None:
    mcp = create_server(ServerConfig(
        credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V"), http_host=host))
    app = mcp.streamable_http_app()
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://192.168.1.10:8000") as http:
        r = await http.post("/mcp", json=init, headers={"Accept": "application/json, text/event-stream"})
        assert r.status_code == status
