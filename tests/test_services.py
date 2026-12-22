import time
from collections.abc import Callable
from typing import Any

import pytest

from cvcue_mcp.application import paging
from cvcue_mcp.application.caller import Caller, CurrentCaller
from cvcue_mcp.application.clients import ClientService
from cvcue_mcp.application.events import EventService
from cvcue_mcp.application.troubleshooting import TroubleshootingService
from cvcue_mcp.application.write_gate import WriteGate
from cvcue_mcp.domain.errors import DomainError, GatewayError
from cvcue_mcp.domain.network.access_points import AccessPoint

MAC = "AA:BB:CC:DD:EE:FF"


class FakeGateway:
    """Answers GETs with reply(path, params) and records them."""

    base_url = "https://x/wifi/api"

    def __init__(self, reply: Callable[[str, dict], Any]) -> None:
        self.reply = reply
        self.calls: list[tuple[str, dict]] = []

    async def get(self, path: str, params: dict | None = None) -> Any:
        self.calls.append((path, params or {}))
        return self.reply(path, params or {})


def as_caller(gateway: FakeGateway) -> CurrentCaller:
    return lambda: Caller(gateway)


def paged(key: str, rows: list, *, cap: int = 500, total: bool = True) -> Callable[[str, dict], dict]:
    def reply(_path: str, q: dict) -> dict:
        start = q["startindex"]
        data = {key: rows[start:start + min(cap, q["pagesize"])]}
        return {**data, "totalCount": len(rows)} if total else data
    return reply


@pytest.mark.parametrize("server", [{}, {"cap": 100}, {"total": False}])
async def test_fetch_all_reads_every_page(server: dict) -> None:
    gw = FakeGateway(paged("clientList", list(range(1200)), **server))
    assert await paging.fetch_all(gw, "/clients") == (list(range(1200)), 1200)
    assert (await paging.fetch_all(gw, "/clients", max_items=700))[0] == list(range(700))


def events(n: int, high_from: int, step_ms: int = 1000) -> list[dict]:
    now = int(time.time() * 1000)
    return [{"id": i, "eventSeverity": "HIGH" if i >= high_from else "LOW", "startTime": now - i * step_ms,
             "summary": f"event {i}"} for i in range(n)]


async def query(rows: list[dict], **kw: Any) -> dict:
    args = {"location_id": None, "hours": 24, "severity": None, "text": None, "mac_address": None, "limit": 100}
    return await EventService(as_caller(FakeGateway(paged("eventList", rows)))).query(**{**args, **kw})


async def test_severity_filter_searches_the_whole_window() -> None:
    d = await query(events(500, high_from=400), severity=["high"])
    assert (d["count"], d["truncated"], d["events"][0]["id"]) == (100, False, 400)
    d = await query(events(500, high_from=300), severity=["HIGH"])
    assert (d["count"], d["truncated"]) == (100, True)


async def test_event_search_stops_at_the_window_and_the_scan_limit() -> None:
    d = await query(events(500, high_from=0, step_ms=60_000), hours=1)
    assert d["count"] in (60, 61)
    assert d["truncated"] is False
    d = await query(events(5400, high_from=5300), severity=["HIGH"])
    assert (d["count"], d["truncated"]) == (0, True)


async def test_ipv6_clients_are_searched_by_their_own_field() -> None:
    gw = FakeGateway(lambda _p, q: {"clientList": [{"macAddress": MAC}] if "ipv6addresses" in q else []})
    service = ClientService(as_caller(gw), WriteGate(as_caller(gw)))
    assert (await service.find("2001:db8::1"))["matched_on"] == "ipv6addresses"


@pytest.mark.parametrize(("ip", "field"), [("192.168.100.101", "ipaddress"), ("fe80::1234:5678", "ipv6addresses")])
async def test_ip_addresses_with_twelve_digits_are_searched_as_ips(ip: str, field: str) -> None:
    gw = FakeGateway(lambda _p, q: {"clientList": [{"macAddress": MAC}] if q.get(field) == [ip] else []})
    service = ClientService(as_caller(gw), WriteGate(as_caller(gw)))
    assert (await service.find(ip))["matched_on"] == field


async def test_failed_client_lookup_is_not_reported_as_not_found() -> None:
    def reply(path: str, _q: dict) -> Any:
        if path == "/clients":
            raise GatewayError("HTTP 500")
        return []

    d = await TroubleshootingService(as_caller(FakeGateway(reply))).client_report(MAC, 1)
    assert "HTTP 500" in d["client"]["error"]
    with pytest.raises(DomainError, match="not found"):
        await TroubleshootingService(as_caller(FakeGateway(lambda _p, _q: []))).client_report(MAC, 1)


def test_ap_radio_fields_and_ignored_config() -> None:
    ap = AccessPoint({"configPushStatus": "CONFIG_IGNORED",
                      "radios": [{"radioId": 1, "noiseFloor": -95, "operatingBand": "BAND_5_GHZ"}]})
    assert ap.has_problem
    assert ap.summary()["radios"] == [{"radioId": 1, "noiseFloor": -95, "operatingBand": "BAND_5_GHZ"}]
    assert not AccessPoint({"configPushStatus": "APPLIED"}).has_problem


@pytest.mark.parametrize(("days_ago", "problem"), [(1, True), (6, True), (8, False), (400, False)])
def test_only_a_recent_crash_is_a_problem(days_ago: int, problem: object) -> None:
    crashed = int((time.time() - days_ago * 86400) * 1000)
    assert AccessPoint({"lastCrashedTime": crashed}).has_problem is problem


@pytest.mark.parametrize("never", [None, 0, -1])
def test_an_ap_that_never_crashed_has_no_problem(never: int | None) -> None:
    assert not AccessPoint({"lastCrashedTime": never}).has_problem


@pytest.mark.parametrize(("count", "total", "truncated"), [(1200, 1200, False), (5400, 5000, True)])
async def test_event_summary_counts_the_window(count: int, total: int, truncated: object) -> None:
    gw = FakeGateway(paged("eventList", events(count, high_from=1000)))
    d = await EventService(as_caller(gw)).summary(None, 24)
    assert (d["total_events"], d["truncated"]) == (total, truncated)
    assert d["by_severity"] == {"LOW": 1000, "HIGH": total - 1000}
