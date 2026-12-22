"""Events (alerts)."""

from __future__ import annotations

from collections.abc import Callable

from ..domain.network.events import NetworkEvent, event_rollup
from ..domain.network.timestamps import TimeWindow
from .caller import CurrentCaller
from .paging import pages

_EVENT_PAGE = 200
_MAX_EVENTS = 1000
_MAX_SCANNED = 5000     # events read per call, whether or not they match


class EventService:
    def __init__(self, caller: CurrentCaller) -> None:
        self._caller = caller

    async def _recent(self, location_id: int | None, hours: float, limit: int, *, mac: list[str] | None = None,
                      wanted: Callable[[NetworkEvent], bool] = lambda _: True) -> tuple[list[NetworkEvent], bool]:
        """
        Newest-first events of the last `hours` that are `wanted`, up to `limit`, and whether the search
        stopped before the end of the window (more events may match).
        """
        cutoff = TimeWindow.last_hours(hours).start_ms
        out: list[NetworkEvent] = []
        scanned = 0
        async for batch, _ in pages(self._caller().gateway, "/events", {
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
