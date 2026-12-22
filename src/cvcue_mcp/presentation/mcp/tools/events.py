"""Event (alert) tools."""

from typing import Annotated

from pydantic import Field

from ....application.events import EventService
from ..params import Hours, LocationScope
from ..toolkit import Toolbox


def register(toolbox: Toolbox, events: EventService) -> None:
    tool = toolbox.group("Events")

    @tool("Query events")
    async def cvcue_query_events(
        *,
        location_id: LocationScope = None,
        hours: Hours = 24,
        severity: Annotated[list[str] | None, Field(description=(
            "Keep only these severities (e.g. ['HIGH','MEDIUM'])"
        ))] = None,
        text: Annotated[str | None, Field(description="Case-insensitive substring match on the event summary")] = None,
        mac_address: Annotated[list[str] | None, Field(description="Events involving these device MACs")] = None,
        limit: Annotated[int, Field(description="Max events returned", ge=1, le=1000)] = 100,
    ) -> dict:
        """
        Recent CV-CUE events/alerts (WIPS, connectivity, system),
        newest first, with severity, category, type, summary and timestamps.
        truncated=true means the search stopped at `limit` or after 5000 events, so
        older events in the window may match too: narrow the window or location.
        """
        return await events.query(
            location_id=location_id, hours=hours, severity=severity, text=text, mac_address=mac_address,
            limit=limit,
        )

    @tool("Summarize events")
    async def cvcue_event_summary(
        location_id: LocationScope = None,
        hours: Hours = 24,
    ) -> dict:
        """
        Summarize events in a time window: totals by severity, category and type,
        the most frequent summaries, and the latest high-severity events.
        truncated=true means only the newest 5000 events of the window were counted.
        """
        return await events.summary(location_id, hours)
