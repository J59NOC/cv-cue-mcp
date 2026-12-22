"""Switches and wired hosts seen from the APs."""

from __future__ import annotations

from .paging import fetch_page
from .ports import GatewayProvider


class WiredService:
    def __init__(self, gateway: GatewayProvider) -> None:
        self._gateway = gateway

    async def list_switches(self, location_id: int | None, start: int, page_size: int) -> dict:
        rows, total = await fetch_page(self._gateway(), "/switches", {"locationid": location_id}, start, page_size)
        return {"total": total, "count": len(rows), "switches": rows}

    async def list_clients(self, location_id: int | None, start: int, page_size: int) -> dict:
        rows, total = await fetch_page(self._gateway(), "/wiredclients", {"locationid": location_id}, start, page_size)
        return {"total": total, "count": len(rows), "wired_clients": rows}
