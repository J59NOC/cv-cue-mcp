"""CV-CUE's paged list responses."""

from __future__ import annotations

from typing import Any

from .ports import CvcueGateway

MAX_PAGE_SIZE = 500

# Keys CV-CUE uses for the record list inside paged responses
_LIST_KEYS = (
    "managedDevices", "managedWifiRadios", "clientList", "eventList", "apList", "switches",
    "wiredClientList", "clientEvents", "deviceLogs", "bleDeviceList", "networkList", "checkpointList",
    "afcLogs", "deviceDebugLogSessions", "sessionList", "clientInfos", "groups", "radios", "samples",
    "data", "list", "content", "items", "results",
)


def rows_of(data: Any) -> list[Any]:
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in _LIST_KEYS:
            if isinstance(data.get(key), list):
                return data[key]
    return []


def total_of(data: Any, default: int) -> int:
    if isinstance(data, dict) and isinstance(data.get("totalCount"), int):
        return data["totalCount"]
    return default


def page_params(start: int = 0, size: int = 50, total: bool = True) -> dict[str, Any]:
    """CV-CUE paging: startindex is a 0-based record offset."""
    return {"startindex": start, "pagesize": size, "totalcountrequired": total}


async def fetch_page(gateway: CvcueGateway, path: str, params: dict[str, Any], start: int,
                     page_size: int) -> tuple[list[Any], int]:
    """One page as (rows, total)."""
    data = await gateway.get(path, params={**page_params(start, min(page_size, MAX_PAGE_SIZE)), **params})
    rows = rows_of(data)
    return rows, total_of(data, len(rows))


async def fetch_all(
    gateway: CvcueGateway,
    path: str,
    params: dict[str, Any] | None = None,
    page_size: int = MAX_PAGE_SIZE,
    max_items: int = 10000,
) -> tuple[list[Any], int]:
    """Walk startindex/pagesize pages and return (rows, totalCount)."""
    rows: list[Any] = []
    total = 0
    start = 0
    session_id = None
    while True:
        q = {**(params or {}), **page_params(start, page_size, True)}
        if session_id:
            q["pagingSessionId"] = session_id
        data = await gateway.get(path, params=q)
        batch = rows_of(data)
        total = total_of(data, len(rows) + len(batch))
        if isinstance(data, dict) and data.get("pagingSessionId"):
            session_id = data["pagingSessionId"]
        rows.extend(batch)
        if not batch or len(rows) >= total or len(rows) >= max_items or len(batch) < page_size:
            return rows[:max_items], total
        start += len(batch)
