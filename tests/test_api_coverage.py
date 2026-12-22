import json
import time
from typing import Any

import httpx
import pytest

from cvcue_mcp.application.system import SystemService
from cvcue_mcp.application.troubleshooting import TroubleshootingService
from cvcue_mcp.application.write_gate import WriteGate
from cvcue_mcp.bootstrap.local import create_server
from cvcue_mcp.config.local import BUNDLED_SPEC, ServerConfig
from cvcue_mcp.domain.catalog.api_catalog import ApiCatalog
from cvcue_mcp.domain.network.audit import parse_audit_log
from cvcue_mcp.domain.tenancy.credentials import CvcueCredentials
from cvcue_mcp.infrastructure.cvcue.client import CvcueClient

from .test_services import FakeGateway
from .test_tools import call

BASE = "https://awm.example.com/wifi/api"
AUDIT = ('Date (GMT),Module,Login Name,Type,Status,Message\n'
         '"Aug 4, 2020 3:38:10 AM","API","KEY-1","Access","Success","Login succeeded, [KEY-1]"\n'
         '"Aug 4, 2020 12:05:00 PM","GUI","ada","SSID","Success","Changed ""Corp"""\n')


@pytest.fixture(scope="module")
def catalog() -> ApiCatalog:
    return ApiCatalog(json.loads(BUNDLED_SPEC.read_text(encoding="utf-8")))


def test_deprecated_endpoints_are_marked_and_listed_last(catalog: ApiCatalog) -> None:
    hits = catalog.search("voip application traffic")
    assert [h.get("deprecated", False) for h in hits] == [False] * (len(hits) - 1) + [True]
    assert hits[-1]["path"] == "/applications/voip"
    assert catalog.describe("GET", "/applications/voip", 0)["deprecated"] is True
    assert "deprecated" not in catalog.describe("GET", "/clients", 0)
    params = catalog.describe("GET", "/manageddevices/aps/radios", 0)["parameters"]
    assert [p["name"] for p in params if p.get("deprecated")] == ["rfutilization"]


def test_unsupported_endpoints_are_marked(catalog: ApiCatalog) -> None:
    assert "upload" in catalog.describe("POST", "/manageddevices/import", 0)["limitation"]
    assert "file" in catalog.describe("GET", "/system/backup/bundles/download", 0)["limitation"]
    assert "limitation" not in catalog.describe("GET", "/system/auditlogs", 0)
    assert catalog.needs_upload("PUT", "/manageddevices/aps/certificates/tag-1")      # placeholder filled in
    assert not catalog.needs_upload("POST", "/locations")
    assert not catalog.needs_upload("POST", "/no/such/path")


async def execute(monkeypatch: pytest.MonkeyPatch, response: httpx.Response, **args: Any) -> tuple[dict, list]:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/session"):
            return httpx.Response(200, json={})
        seen.append(request)
        return response

    orig = CvcueClient.__init__
    monkeypatch.setattr(CvcueClient, "__init__",
                        lambda self, creds: orig(self, creds, transport=httpx.MockTransport(handler)))
    mcp = create_server(ServerConfig(
        credentials=CvcueCredentials(base_url=BASE, key_id="K", key_value="V"), enable_writes=True,
        openapi_spec_path=str(BUNDLED_SPEC)))
    return await call(mcp, "cvcue_api_execute", args), seen


async def test_uploads_are_refused_before_sending(monkeypatch: pytest.MonkeyPatch) -> None:
    d, seen = await execute(monkeypatch, httpx.Response(200), method="PUT",
                            path="/manageddevices/aps/certificates/{tagname}", path_params={"tagname": "t1"})
    assert not d["ok"]
    assert "file upload" in d["message"]
    assert seen == []


async def test_csv_is_accepted_and_returned_as_text(monkeypatch: pytest.MonkeyPatch) -> None:
    csv = httpx.Response(200, content=AUDIT.encode(), headers={"Content-Type": "application/csv"})
    d, seen = await execute(monkeypatch, csv, method="GET", path="/system/auditlogs")
    assert d["data"] == AUDIT
    assert seen[0].headers["accept"] == "application/json, */*;q=0.5"


@pytest.mark.parametrize("content_type", ["application/zip", "text/plain"])
async def test_binary_responses_are_described(monkeypatch: pytest.MonkeyPatch, content_type: str) -> None:
    body = b"PK\x03\x04\x00\x00\xff"
    d, _ = await execute(monkeypatch, httpx.Response(200, content=body, headers={"Content-Type": content_type}),
                         method="GET", path="/system/backup/bundles/download")
    assert (d["data"]["binary"], d["data"]["content_type"], d["data"]["bytes"]) == (True, content_type, 7)


async def test_calling_a_deprecated_endpoint_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    d, _ = await execute(monkeypatch, httpx.Response(200, json=[]), method="GET", path="/applications/voip")
    assert d["message"].endswith("(deprecated by Arista)")


def test_audit_log_is_parsed_newest_first() -> None:
    entries = parse_audit_log("\ufeff" + AUDIT.replace(" AM", "\u202fAM"))
    assert [e["Login Name"] for e in entries] == ["ada", "KEY-1"]
    assert entries[0]["Message"] == 'Changed "Corp"'
    assert [e["Login Name"] for e in parse_audit_log(AUDIT.replace("Aug", "août"))] == ["KEY-1", "ada"]
    assert parse_audit_log(None) == []


async def test_audit_log_filters_and_limits() -> None:
    gw = FakeGateway(lambda _p, _q: AUDIT)
    service = SystemService(lambda: gw, WriteGate(lambda: False, lambda: None))
    d = await service.audit_log(2, text="LOGIN SUCC", limit=10)
    assert (d["total"], d["entries"][0]["Login Name"]) == (1, "KEY-1")
    d = await service.audit_log(2, text=None, limit=1)
    assert (d["total"], d["count"]) == (2, 1)
    q = gw.calls[0][1]
    assert q["totime"] - q["fromtime"] == 2 * 3_600_000


async def test_application_health_is_worst_first_without_superseded_fields() -> None:
    apps = [{"applicationName": "good", "avgPercentBadTime": 1, "avgPercentBadTimeMillis": 1.5},
            {"applicationName": "old server", "avgPercentBadTime": 9},
            {"applicationName": "bad", "avgPercentBadTime": 40, "avgPercentBadTimeMillis": 40.2}]
    d = await TroubleshootingService(lambda: FakeGateway(lambda _p, _q: apps)).application_health(
        None, 24, ssid=None, category="VOIP")
    assert d["applications"] == [{"applicationName": "bad", "avgPercentBadTimeMillis": 40.2},
                                 {"applicationName": "old server", "avgPercentBadTime": 9},
                                 {"applicationName": "good", "avgPercentBadTimeMillis": 1.5}]


@pytest.mark.parametrize("metrics_fail", [False, True])
async def test_connectivity_tests(metrics_fail: object) -> None:
    now = int(time.time() * 1000)
    sessions = [{"sessionId": 1, "result": "SUCCESS", "ssid": "Corp", "startTime": now - 7_200_000},
                {"sessionId": 2, "result": "FAILURE", "ssid": "Guest", "startTime": now - 60_000,
                 "locationId": {"type": "locallocationid", "id": 7}},
                {"sessionId": 3, "result": "SUCCESS", "ssid": "Corp", "startTime": now - 90_000_000}]

    def reply(path: str, _q: dict) -> Any:
        if not path.endswith("/results"):
            return {"totalCount": 3, "sessionList": sessions}
        if metrics_fail:
            raise RuntimeError("HTTP 403")
        return [{"sessionId": 1, "dnsLatencyInMillis": 4.5, "voipMOS": 4.1, "wanLatencyInMillis": None, "ssid": "Corp"}]

    d = await TroubleshootingService(lambda: FakeGateway(reply)).connectivity_tests(None, 24, 50)
    assert [t["sessionId"] for t in d["tests"]] == [2, 1]          # newest first, 25 hours ago left out
    assert d["tests"][0]["locationId"] == 7
    assert (d["by_result"], d["failures_by_ssid"]) == ({"FAILURE": 1, "SUCCESS": 1}, {"Guest": 1})
    assert d["truncated"] is False
    if metrics_fail:
        assert "403" in d["metrics_error"]
    else:
        assert d["tests"][1]["metrics"] == {"dnsLatencyInMillis": 4.5, "voipMOS": 4.1}
