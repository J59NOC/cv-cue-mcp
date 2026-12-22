"""Events (alerts) and WIPS / rogue APs."""

from __future__ import annotations

from ..domain.network.events import NetworkEvent, event_rollup
from ..domain.network.timestamps import TimeWindow
from ..domain.network.wips import AP_GROUPS, ROGUE, DetectedAp, rogue_overview
from .paging import fetch_all, fetch_page, page_params, rows_of
from .ports import GatewayProvider

_EVENT_PAGE = 200
_MAX_EVENTS = 1000
_SUMMARY_EVENTS = 5000


class EventService:
    def __init__(self, gateway: GatewayProvider) -> None:
        self._gateway = gateway

    async def _recent(self, location_id: int | None, hours: float, limit: int,
                      mac: list[str] | None = None) -> list[NetworkEvent]:
        """Newest-first events within the last `hours`, up to `limit`."""
        gateway = self._gateway()
        cutoff = TimeWindow.last_hours(hours).start_ms
        out: list[NetworkEvent] = []
        start = 0
        while len(out) < limit:
            batch = rows_of(await gateway.get("/events", params={
                **page_params(start, _EVENT_PAGE, total=False), "locationid": location_id,
                "sortcolumn": "startTime", "sortascending": False, "macaddress": mac,
            }))
            for event in map(NetworkEvent, batch):
                if event.started_before(cutoff):
                    return out
                out.append(event)
            if len(batch) < _EVENT_PAGE:
                break
            start += len(batch)
        return out[:limit]

    async def query(self, *, location_id: int | None, hours: float, severity: list[str] | None, text: str | None,
                    mac_address: list[str] | None, limit: int) -> dict:
        limit = min(limit, _MAX_EVENTS)
        # severity and text are filtered here, so read more than we return
        events = await self._recent(location_id, hours, limit * 3, mac_address)
        if severity:
            wanted = {s.upper() for s in severity}
            events = [e for e in events if e.severity in wanted]
        if text:
            events = [e for e in events if e.mentions(text)]
        events = events[:limit]
        return {"hours": hours, "count": len(events), "events": [e.summary() for e in events]}

    async def summary(self, location_id: int | None, hours: float) -> dict:
        events = await self._recent(location_id, hours, _SUMMARY_EVENTS)
        return {
            "hours": hours,
            "total_events": len(events),
            "truncated": len(events) >= _SUMMARY_EVENTS,
            **event_rollup(events),
        }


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
