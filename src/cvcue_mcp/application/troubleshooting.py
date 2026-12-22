"""Network health and client troubleshooting."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable
from typing import Any

from ..domain.errors import DomainError, NotFoundError
from ..domain.network.clients import WifiClient
from ..domain.network.experience import application_health, connectivity_tests, tests_rollup
from ..domain.network.mac import MacAddress
from ..domain.network.timestamps import TimeWindow, iso
from .caller import CurrentCaller
from .paging import fetch_all, fetch_page, page_params, rows_of

log = logging.getLogger(__name__)

CLIENT_EVENTS = "/troubleshooting/clientevents"
_TESTS = "/troubleshooting/clientconnectivity/sessions"
_MAX_TESTS = 5000          # read per call: the API can't filter them by time
_MAX_TESTS_SHOWN = 200


async def _section(call: Awaitable[Any]) -> Any:
    """One part of a report: a failure (e.g. missing permission) is reported in place."""
    try:
        return await call
    except DomainError as exc:
        log.debug("Report section unavailable", exc_info=True)
        return {"error": str(exc)[:300], **({"details": exc.details} if exc.details else {})}


class TroubleshootingService:
    def __init__(self, caller: CurrentCaller) -> None:
        self._caller = caller

    async def network_health(self, location_id: int | None, hours: float, ssid: list[str] | None) -> Any:
        window = TimeWindow.last_hours(hours)
        data = await self._caller().gateway.get("/troubleshooting/networkhealth", params={
            **page_params(0, 100), "locationid": location_id, "ssid": ssid,
            "fromtime": window.start_ms, "totime": window.end_ms,
        })
        if not isinstance(data, dict):
            return data
        return {
            "hours": hours,
            "location": data.get("parentLocHealthMetrics"),
            "children": data.get("children"),
            "children_total": data.get("totalCount"),
        }

    async def application_health(self, location_id: int | None, hours: float, *, ssid: str | None,
                                 category: str) -> dict:
        window = TimeWindow.last_hours(hours)
        apps = application_health(rows_of(await self._caller().gateway.get("/applications/health", params={
            "locationid": location_id, "ssid": ssid, "applicationcategory": category.upper(),
            "fromtime": window.start_ms, "totime": window.end_ms,
        })))
        return {"hours": hours, "count": len(apps), "applications": apps}

    async def connectivity_tests(self, location_id: int | None, hours: float, limit: int) -> dict:
        gateway = self._caller().gateway
        window = TimeWindow.last_hours(hours)
        (sessions, total), details = await asyncio.gather(
            fetch_all(gateway, _TESTS, {"locationid": location_id}, max_items=_MAX_TESTS),
            _section(gateway.get(f"{_TESTS}/results", params={
                "locationid": location_id, "fromtime": window.start_ms, "totime": window.end_ms,
            })),
        )
        tests = connectivity_tests(sessions, rows_of(details), window.start_ms)
        out = {"hours": hours, "total": len(tests), "truncated": len(sessions) < total, **tests_rollup(tests),
               "tests": tests[:max(1, min(limit, _MAX_TESTS_SHOWN))]}
        if isinstance(details, dict) and "error" in details:
            out["metrics_error"] = details["error"]
        return out

    async def client_events(self, *, mac_address: str | None, event_type: list[str] | None, location_id: int | None,
                            hours: float, ssid: str | None, ap_name: str | None, start: int,
                            page_size: int) -> dict:
        window = TimeWindow.last_hours(hours)
        rows, total = await fetch_page(self._caller().gateway, CLIENT_EVENTS, {
            "locationid": location_id,
            "clienteventtype": event_type or ["Failure"],
            "fromtime": window.start_ms, "totime": window.end_ms,
            "macpattern": MacAddress.normalize(mac_address) if mac_address else None,
            "ssidpattern": ssid, "apnamepattern": ap_name, "sortascendinglybytime": False,
        }, start, page_size)
        return {"total": total, "count": len(rows), "events": rows}

    async def device_logs(self, location_id: int | None, start: int, page_size: int) -> dict:
        rows, total = await fetch_page(self._caller().gateway, "/troubleshooting/devicelogs", {
            "locationid": location_id, "sortascending": False,
        }, start, page_size)
        return {"total": total, "count": len(rows), "logs": rows}

    async def client_report(self, mac_address: str, hours: float) -> dict:
        gateway = self._caller().gateway
        mac = MacAddress.parse(mac_address)
        window = TimeWindow.last_hours(hours)
        between = {"fromtime": window.start_ms, "totime": window.end_ms}

        record, history, conn_logs, failures, inferences = await asyncio.gather(
            _section(gateway.get("/clients", params={**page_params(0, 5), "macaddress": [mac]})),
            _section(gateway.get(f"/clients/{mac}/associationhistory")),
            _section(gateway.get("/clients/connectionlogs", params={
                "clientmacaddress": mac, **between, "limit": 200,
            })),
            _section(gateway.get(CLIENT_EVENTS, params={
                **page_params(0, 100), "macpattern": mac, "clienteventtype": ["Failure"],
                **between, "sortascendinglybytime": False,
            })),
            _section(gateway.get(f"/troubleshooting/inferences/clients/{mac}")),
        )
        lookup_failed = isinstance(record, dict) and "error" in record
        rows = [] if lookup_failed else rows_of(record)
        no_history = (isinstance(history, list) and not history) or (
            isinstance(history, dict) and "CLIENT_RECORD_NOT_FOUND" in str(history) and "error" in history
        )
        if not rows and not lookup_failed and no_history:
            raise NotFoundError(f"Client {mac} not found in CV-CUE (no client record and no association history)")
        return {
            "mac": mac,
            "window": {"from": iso(window.start_ms), "to": iso(window.end_ms)},
            "client": WifiClient(rows[0]).summary() if rows else record,
            "association_history": history,
            "connection_logs": conn_logs,
            "failure_events": failures,
            "inferences": inferences,
        }
