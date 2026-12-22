"""Events (alerts) and WIPS / rogue AP tools."""

from typing import Annotated

from pydantic import Field

from ....application.events import EventService, WipsService
from ..toolkit import ToolRegistrar, ok


def register(tool: ToolRegistrar, events: EventService, wips: WipsService) -> None:

    @tool
    async def cvcue_query_events(
        *,
        location_id: Annotated[int | None, Field(description="Scope to a location subtree")] = None,
        hours: Annotated[float, Field(description="Look-back window in hours (default 24)")] = 24,
        severity: Annotated[list[str] | None, Field(description=(
            "Keep only these severities (e.g. ['HIGH','MEDIUM'])"
        ))] = None,
        text: Annotated[str | None, Field(description="Case-insensitive substring match on the event summary")] = None,
        mac_address: Annotated[list[str] | None, Field(description="Events involving these device MACs")] = None,
        limit: Annotated[int, Field(description="Max events returned (default 100, max 1000)")] = 100,
    ) -> dict:
        """
        Recent CV-CUE events/alerts (WIPS, performance, connectivity, system),
        newest first, with severity, category, type, summary and timestamps.
        truncated=true means the search stopped at `limit` or after 5000 events, so
        older events in the window may match too: narrow the window or location.
        """
        return ok(await events.query(
            location_id=location_id, hours=hours, severity=severity, text=text, mac_address=mac_address,
            limit=limit,
        ))

    @tool
    async def cvcue_event_summary(
        location_id: Annotated[int | None, Field(description="Scope to a location subtree")] = None,
        hours: Annotated[float, Field(description="Look-back window in hours (default 24)")] = 24,
    ) -> dict:
        """
        Summarize events in a time window: totals by severity, category and type,
        the most frequent summaries, and the latest high-severity events.
        truncated=true means only the newest 5000 events of the window were counted.
        """
        return ok(await events.summary(location_id, hours))

    @tool
    async def cvcue_list_rogue_aps(
        *,
        group: Annotated[str, Field(description=(
            "Classification: ROGUE (default), EXTERNAL, UNCATEGORIZED, AUTHORIZED"
        ))] = "ROGUE",
        location_id: Annotated[int | None, Field(description="Scope to a location subtree")] = None,
        active_only: Annotated[bool, Field(description="Only APs currently seen on the air")] = True,
        start: Annotated[int, Field(description="0-based record offset")] = 0,
        page_size: Annotated[int, Field(description="Records per page (max 500)")] = 50,
    ) -> dict:
        """
        List APs detected by CV-CUE WIPS sensors by classification (rogue, external
        neighbor, uncategorized, authorized) with SSIDs, vendor, signal and clients.
        """
        return ok(await wips.list(
            group, location_id=location_id, active_only=active_only, start=start, page_size=page_size,
        ))

    @tool
    async def cvcue_rogue_ap_summary(
        location_id: Annotated[int | None, Field(description="Scope to a location subtree")] = None,
    ) -> dict:
        """
        WIPS overview: number of detected (non-managed) APs per classification,
        rogue APs with associated clients, top vendors and top SSIDs among rogues.
        """
        return ok(await wips.rogue_summary(location_id))
