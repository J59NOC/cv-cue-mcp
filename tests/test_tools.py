import json
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from mcp.types import CallToolResult

from cvcue_mcp.application import paging
from cvcue_mcp.bootstrap.local import create_server
from cvcue_mcp.config.local import ServerConfig
from cvcue_mcp.domain.errors import DomainError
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




def result_of(r: CallToolResult) -> dict:
    """The result, checked against what every tool promises."""
    if r.structuredContent is None:            # refused by the SDK's input validation
        assert r.isError
        return {"status": "error", "message": r.content[0].text, "error": {"code": "invalid_arguments"}}
    assert json.loads(r.content[0].text) == r.structuredContent
    assert r.isError == (r.structuredContent["status"] == "error")
    return r.structuredContent


async def call(mcp: FastMCP, name: str, args: dict | None = None) -> dict:
    async with create_connected_server_and_client_session(mcp) as s:
        return result_of(await s.call_tool(name, args or {}))


def server(upstream: Callable[[httpx.Request], httpx.Response] | None = None, **config: Any) -> FastMCP:
    """A local server whose CV-CUE is `upstream` (default: the handler above)."""
    creds = CvcueCredentials(base_url=BASE, key_id="K", key_value="V")
    return create_server(ServerConfig(credentials=creds, **config),
                         partial(CvcueClient, transport=httpx.MockTransport(upstream or handler)))


def test_flatten_tree() -> None:
    rows = {r["id"]: r for r in locations.flatten_tree(TREE)}
    assert rows[7]["path"] == "Root / HQ / Floor 1"
    assert rows[7]["parentId"] == 5


async def test_write_preview_names_the_local_user() -> None:
    credentials = CvcueCredentials(BASE, username="admin", password="pw")
    mcp = create_server(ServerConfig(credentials, enable_writes=True, write_guard=True),
                        partial(CvcueClient, transport=httpx.MockTransport(handler)))
    d = await call(mcp, "cvcue_reboot_aps", {"mac_addresses": ["00:11:74:00:00:01"], "confirm": True})
    assert d["data"]["target"] == f"CV-CUE {BASE} as admin"


def test_shared_helpers() -> None:
    assert MacAddress.normalize("0011.7400.00aa") == "00:11:74:00:00:AA"
    assert paging.rows_of({"clientEvents": [1, 2]}) == [1, 2]
    assert paging.total_of({"totalCount": 9}, 0) == 9
    assert timestamps.iso(0) == 0


async def test_tool_count_and_names() -> None:
    mcp = server()
    names = {t.name for t in await mcp.list_tools()}
    assert len(names) >= 30
    assert all(n.startswith("cvcue_") for n in names)


async def test_ap_health_summary() -> None:
    d = await call(server(), "cvcue_ap_health_summary")
    assert d["status"] == "ok"
    data = d["data"]
    assert data["total"] == 2
    assert data["online"] == 1
    assert data["offline"] == 1
    assert data["clients_associated"] == 12
    assert data["aps_with_problems"][0]["name"] == "ap2"


async def test_writes_disabled_blocks_reboot() -> None:
    mcp = server()
    d = await call(mcp, "cvcue_reboot_aps", {"mac_addresses": ["00:11:74:00:00:01"], "confirm": True})
    assert d["status"] == "error"
    assert "CVCUE_ENABLE_WRITES" in d["message"]
    d = await call(mcp, "cvcue_api_write", {"method": "DELETE", "path": "/locations"})
    assert d["status"] == "error"
    assert "CVCUE_ENABLE_WRITES" in d["message"]


async def test_reboot_requires_confirm() -> None:
    mcp = server(enable_writes=True)
    d = await call(mcp, "cvcue_reboot_aps", {"mac_addresses": ["001174000001"]})
    assert d["status"] == "error"
    assert "confirm" in d["message"]
    d = await call(mcp, "cvcue_reboot_aps", {"mac_addresses": ["001174000001"], "confirm": True})
    assert d["status"] == "ok"
    assert d["data"]["rebooted"] == ["00:11:74:00:00:01"]


async def test_spec_discovery_tools() -> None:
    mcp = server()
    d = await call(mcp, "cvcue_api_modules")
    assert d["status"] == "ok"
    assert d["data"]["total_operations"] >= 600
    d = await call(mcp, "cvcue_api_search", {"keyword": "reboot", "method_filter": "POST"})
    assert any(r["path"] == "/manageddevices/aps/reboot" for r in d["data"]["results"])
    d = await call(mcp, "cvcue_api_schema", {"path": "/clients", "method": "GET", "ref_depth": 1})
    assert d["status"] == "ok"
    assert any(p["name"] == "macaddress" for p in d["data"]["parameters"])
    d = await call(mcp, "cvcue_api_schema", {"path": "/nope", "method": "GET"})
    assert d["status"] == "error"


async def test_execute_requires_path_params() -> None:
    mcp = server()
    d = await call(mcp, "cvcue_api_read", {"path": "/clients/{macaddress}/snapshots"})
    assert d["status"] == "error"
    assert "path_params" in d["message"]


async def test_prompts_listed_and_rendered() -> None:
    mcp = server()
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


async def test_local_write_guard_and_file_notes(tmp_path: Path) -> None:
    mcp = server(enable_writes=True, write_guard=True, notes_path=str(tmp_path / "notes.json"))
    args = {"mac_addresses": ["00:11:74:00:00:01"], "confirm": True}
    d = await call(mcp, "cvcue_reboot_aps", args)
    assert d["status"] == "confirm_required"
    d = await call(mcp, "cvcue_reboot_aps", {**args, "confirm_token": d["data"]["confirm_token"]})
    assert d["status"] == "ok"
    assert d["data"]["rebooted"] == ["00:11:74:00:00:01"]
    d = await call(mcp, "cvcue_save_endpoint_note",
                   {"method": "get", "path": "/manageddevices/aps", "note": "active=true filters to online APs"})
    assert d["status"] == "ok"
    assert (tmp_path / "notes.json").exists()
    d = await call(mcp, "cvcue_api_schema", {"path": "/manageddevices/aps"})
    assert d["data"]["your_notes"][0]["note"].startswith("active=true")


@pytest.mark.parametrize("content", ['[{"id": "n_1", "note": "keep me"},]', '{"notes": []}', '[{"id": "n_1"}]'])
async def test_a_damaged_notes_file_is_not_overwritten(tmp_path: Path, content: str) -> None:
    path = tmp_path / "notes.json"
    path.write_text(content, encoding="utf-8")
    mcp = server(notes_path=str(path))
    endpoint = {"path": "/manageddevices/aps"}
    d = await call(mcp, "cvcue_save_endpoint_note", {**endpoint, "method": "GET", "note": "a new note"})
    assert d["status"] == "error"
    assert "notes.json" in d["message"]
    assert (await call(mcp, "cvcue_delete_endpoint_note", {"note_id": "n_1"}))["status"] == "error"
    assert path.read_text(encoding="utf-8") == content
    assert (await call(mcp, "cvcue_api_schema", endpoint))["data"]["your_notes"] == []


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
    with pytest.raises(DomainError, match="not a MAC"):
        MacAddress.parse("../../session")


@pytest.mark.parametrize("value", [
    "aa:bb:cc:dd:ee:ff", "AA-BB-CC-DD-EE-FF", "aa.bb.cc.dd.ee.ff", "aa bb cc dd ee ff",
    "aabb.ccdd.eeff", "aabb-ccdd-eeff", "aabb:ccdd:eeff", "aabbcc-ddeeff", "aabbccddeeff", "\taabbccddeeff\n",
])
def test_every_common_mac_notation_is_accepted(value: str) -> None:
    assert MacAddress.parse(value) == "AA:BB:CC:DD:EE:FF"


@pytest.mark.parametrize("value", [
    "192.168.100.101", "fe80::1234:5678", "fd00::abcd:1234", "aa:bb-cc:dd-ee:ff", "aabbccddee", "aabbccddeeff00",
])
def test_ip_addresses_with_twelve_digits_are_not_macs(value: str) -> None:
    assert not MacAddress.is_valid(value)


def test_rows_of_radios_key() -> None:
    assert paging.rows_of({"totalCount": 1, "managedWifiRadios": [{"radioId": 1}]}) == [{"radioId": 1}]


async def test_path_tools_reject_non_mac() -> None:
    mcp = server(enable_writes=True)
    d = await call(mcp, "cvcue_client_association_history", {"mac_address": "x/../../session"})
    assert d["status"] == "error"
    assert "not a MAC" in d["message"]
    d = await call(mcp, "cvcue_reboot_aps", {"mac_addresses": [], "confirm": True})
    assert d["status"] == "error"
    assert "at least one" in d["message"]


async def test_execute_validates_method_and_path() -> None:
    mcp = server()
    for method in ("TRACE", "GET"):
        d = await call(mcp, "cvcue_api_write", {"method": method, "path": "/system/version"})
        assert d["error"]["code"] == "invalid_arguments"
    d = await call(mcp, "cvcue_api_read", {"path": "/locations/../session"})
    assert d["status"] == "error"
    assert "Invalid API path" in d["message"]
    d = await call(mcp, "cvcue_api_read", {"path": "/clients/{macaddress}/snapshots",
                                              "path_params": {"macaddress": "AA:BB/../x"}})
    assert d["status"] == "ok"
    assert d["message"] == "GET /clients/AA:BB%2F..%2Fx/snapshots → OK"


async def test_offline_ap_location_flattened() -> None:
    d = await call(server(), "cvcue_ap_health_summary")
    assert all(not isinstance(a.get("locationId"), dict) for a in d["data"]["offline_aps"])


async def test_client_health_excludes_overheard_devices() -> None:
    def h(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/session"):
            return httpx.Response(201, json={})
        mine = {"macAddress": "AA:00:00:00:00:01", "group": "AUTHORIZED",
                "radio": {"assocManagedDeviceBoxId": 7, "ssid": "Corp", "signalStrength": -55}}
        neighbour = {"macAddress": "AA:00:00:00:00:02", "group": "EXTERNAL",
                     "radio": {"assocManagedDeviceBoxId": 0, "ssid": "", "signalStrength": -5000},
                     "bestSignalStrength": -91}
        return httpx.Response(200, json={"totalCount": 2, "clientList": [mine, neighbour]})

    d = await call(server(h), "cvcue_client_health_summary")
    data = d["data"]
    assert data["connected_clients"] == 1
    assert data["detected_not_connected"] == 1
    assert data["detected_by_group"] == {"EXTERNAL": 1}
    assert data["by_ssid"] == {"Corp": 1}
    assert data["by_signal"] == {"excellent (>= -60 dBm)": 1}


@pytest.mark.parametrize("path", ["/things?ids=5", "/things#x"])
async def test_execute_rejects_a_query_string_in_the_path(path: str) -> None:
    mcp = server(enable_writes=True)
    d = await call(mcp, "cvcue_api_write", {"method": "DELETE", "path": path})
    assert d["status"] == "error"
    assert "query_params" in d["message"]


async def test_http_sessions_share_the_client() -> None:
    """Over HTTP every MCP session enters the lifespan; one ending must not break the others."""
    mcp = server()
    async with create_connected_server_and_client_session(mcp) as first:
        assert (await call(mcp, "cvcue_list_locations"))["status"] == "ok"          # a second session, now closed
        r = await first.call_tool("cvcue_list_locations", {})
        assert result_of(r)["status"] == "ok"
    assert (await call(mcp, "cvcue_list_locations"))["status"] == "ok"              # and a new one after the last ended


@pytest.mark.parametrize(("host", "status"), [("127.0.0.1", 421), ("0.0.0.0", 200)])  # noqa: S104 - what's tested
async def test_http_host_decides_which_host_headers_are_accepted(host: str, status: int) -> None:
    mcp = server(http_host=host)
    app = mcp.streamable_http_app()
    init = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
    async with app.router.lifespan_context(app), httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://192.168.1.10:8000") as http:
        r = await http.post("/mcp", json=init, headers={"Accept": "application/json, text/event-stream"})
        assert r.status_code == status
