"""Events (alerts) and WIPS / rogue APs."""

from __future__ import annotations

from collections.abc import Callable

from ..domain.network.events import NetworkEvent, event_rollup
from ..domain.network.timestamps import TimeWindow
from ..domain.network.wips import AP_GROUPS, ROGUE, DetectedAp, rogue_overview
from .paging import fetch_all, fetch_page, pages
from .ports import GatewayProvider

_EVENT_PAGE = 200
_MAX_EVENTS = 1000
_MAX_SCANNED = 5000     # events read per call, whether or not they match


class EventService:
    def __init__(self, gateway: GatewayProvider) -> None:
        self._gateway = gateway

    async def _recent(self, location_id: int | None, hours: float, limit: int, *, mac: list[str] | None = None,
                      wanted: Callable[[NetworkEvent], bool] = lambda _: True) -> tuple[list[NetworkEvent], bool]:
        """
        Newest-first events of the last `hours` that are `wanted`, up to `limit`, and whether the search
        stopped before the end of the window (more events may match).
        """
        cutoff = TimeWindow.last_hours(hours).start_ms
        out: list[NetworkEvent] = []
        scanned = 0
        async for batch, _ in pages(self._gateway(), "/events", {
            "locationid": location_id, "sortcolumn": "startTime", "sortascending": False, "macaddress": mac,
        }, _EVENT_PAGE):
            for event in map(NetworkEvent, batch):
                if event.started_before(cutoff):
                    return out, False
                if len(out) >= limit or scanned >= _MAX_SCANNED:
                    return out, True
                scanned += 1
                if wanted(event):
                    out.append(event)
        return out, False

    async def query(self, *, location_id: int | None, hours: float, severity: list[str] | None, text: str | None,
                    mac_address: list[str] | None, limit: int) -> dict:
        severities = {s.upper() for s in severity or []}

        def wanted(event: NetworkEvent) -> bool:
            return (not severities or event.severity in severities) and (not text or event.mentions(text))

        events, truncated = await self._recent(location_id, hours, max(1, min(limit, _MAX_EVENTS)),
                                               mac=mac_address, wanted=wanted)
        return {"hours": hours, "count": len(events), "truncated": truncated,
                "events": [e.summary() for e in events]}

    async def summary(self, location_id: int | None, hours: float) -> dict:
        events, truncated = await self._recent(location_id, hours, _MAX_SCANNED)
        return {"hours": hours, "total_events": len(events), "truncated": truncated, **event_rollup(events)}


class WipsService:
    PATH = "/aps"

    def __init__(self, gateway: GatewayProvider) -> None:
        self._gateway = gateway

    @staticmethod
    def _detected(location_id: int | None, group: str, *, active_only: bool = True) -> dict:
        """Filter for APs the sensors detected, leaving out our own managed ones."""
        return {"locationid": location_id, "group": [group], "managedap": False,
                "activestatus": True if active_only else None}

    async def list(self, group: str, *, location_id: int | None, active_only: bool, start: int,
                   page_size: int) -> dict:
        group = group.upper()
        wanted = self._detected(location_id, group, active_only=active_only)
        rows, total = await fetch_page(self._gateway(), self.PATH, wanted,
                                       start, page_size)
        return {"group": group, "total": total, "count": len(rows), "aps": [DetectedAp(r).summary() for r in rows]}

    async def rogue_summary(self, location_id: int | None) -> dict:
        gateway = self._gateway()
        totals: dict[str, int] = {}
        for group in AP_GROUPS:
            _, totals[group] = await fetch_page(gateway, self.PATH, self._detected(location_id, group), 0, 1)
        rogues, _ = await fetch_all(gateway, self.PATH, self._detected(location_id, ROGUE), max_items=2000)
        return rogue_overview(totals, [DetectedAp(r) for r in rogues])
