"""Switches and wired hosts seen from the APs."""

from __future__ import annotations

from .caller import CurrentCaller
from .paging import fetch_page


class WiredService:
    def __init__(self, caller: CurrentCaller) -> None:
        self._caller = caller

    async def list_switches(self, location_id: int | None, start: int, page_size: int) -> dict:
        rows, total = await fetch_page(
            self._caller().gateway, "/switches", {"locationid": location_id}, start, page_size)
        return {"total": total, "count": len(rows), "switches": rows}

    async def list_clients(self, location_id: int | None, start: int, page_size: int) -> dict:
        rows, total = await fetch_page(
            self._caller().gateway, "/wiredclients", {"locationid": location_id}, start, page_size)
        return {"total": total, "count": len(rows), "wired_clients": rows}
