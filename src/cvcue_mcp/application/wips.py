"""WIPS: access points the sensors detected that aren't ours."""

from __future__ import annotations

from ..domain.network.wips import AP_GROUPS, ROGUE, DetectedAp, rogue_overview
from .caller import CurrentCaller
from .paging import fetch_all, fetch_page

APS = "/aps"


class WipsService:
    def __init__(self, caller: CurrentCaller) -> None:
        self._caller = caller

    @staticmethod
    def _detected(location_id: int | None, group: str, *, active_only: bool = True) -> dict:
        """Filter for APs the sensors detected, leaving out our own managed ones."""
        return {"locationid": location_id, "group": [group], "managedap": False,
                "activestatus": True if active_only else None}

    async def list(self, group: str, *, location_id: int | None, active_only: bool, start: int,
                   page_size: int) -> dict:
        group = group.upper()
        wanted = self._detected(location_id, group, active_only=active_only)
        rows, total = await fetch_page(self._caller().gateway, APS, wanted, start, page_size)
        return {"group": group, "total": total, "count": len(rows), "aps": [DetectedAp(r).summary() for r in rows]}

    async def rogue_summary(self, location_id: int | None) -> dict:
        gateway = self._caller().gateway
        totals: dict[str, int] = {}
        for group in AP_GROUPS:
            _, totals[group] = await fetch_page(gateway, APS, self._detected(location_id, group), 0, 1)
        rogues, _ = await fetch_all(gateway, APS, self._detected(location_id, ROGUE), max_items=2000)
        return rogue_overview(totals, [DetectedAp(r) for r in rogues])
