"""Location hierarchy tools."""

from typing import Annotated, Literal

from pydantic import Field

from ....application.locations import LocationService
from ....application.outcome import Outcome
from ..params import Confirm, ConfirmToken
from ..toolkit import Effect, Toolbox


def register(toolbox: Toolbox, locations: LocationService) -> None:
    tool = toolbox.group("Locations")

    @tool("List locations")
    async def cvcue_list_locations(
        name_contains: Annotated[str | None, Field(description=(
            "Optional case-insensitive filter on name or path"
        ))] = None,
    ) -> dict:
        """
        List the CV-CUE location hierarchy (folders and floors) as a flat list with
        id, type, parentId and full path. Location ids scope most other tools via
        `location_id` (data for the whole subtree is returned).
        """
        return await locations.list(name_contains)

    @tool("Get location")
    async def cvcue_get_location(
        location_id: Annotated[int, Field(description="Location id (from cvcue_list_locations)")],
    ) -> dict:
        """Get one location with its path and direct children."""
        return await locations.get(location_id)

    @tool("Create location", Effect.CREATE)
    async def cvcue_create_location(
        *,
        name: Annotated[str, Field(description="Name of the new location")],
        parent_id: Annotated[int, Field(description="Parent location id (folders only can hold children)")],
        location_type: Annotated[Literal["folderlocation", "floorlocation"], Field(description=(
            "folderlocation: a campus or building"
        ))] = "folderlocation",
        timezone_id: Annotated[str, Field(description=(
            "Java timezone id, e.g. 'America/Los_Angeles'. Folders only: CV-CUE makes floors inherit the "
            "parent folder's timezone"
        ))] = "UTC",
        venue_id: Annotated[str | None, Field(description="Optional venue id / label")] = None,
        confirm_token: ConfirmToken = None,
    ) -> Outcome:
        """Create a folder or floor location under a parent. Requires writes to be enabled for this connection."""
        return await locations.create(
            name, parent_id=parent_id, location_type=location_type, timezone_id=timezone_id,
            venue_id=venue_id, confirm_token=confirm_token,
        )

    @tool("Delete location", Effect.DESTRUCTIVE)
    async def cvcue_delete_location(
        *,
        location_id: Annotated[int, Field(description="Location id to delete — its child locations are deleted too")],
        confirm: Confirm = False,
        confirm_token: ConfirmToken = None,
    ) -> Outcome:
        """
        Delete a location AND all of its child locations. Irreversible.
        Requires writes to be enabled for this connection, and confirm=true.
        """
        return await locations.delete(location_id, confirm=confirm, confirm_token=confirm_token)
