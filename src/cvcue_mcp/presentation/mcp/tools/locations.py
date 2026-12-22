"""Location hierarchy tools."""

from typing import Annotated

from pydantic import Field

from ....application.locations import LocationService
from ..toolkit import CONFIRM_HELP, ToolRegistrar, ok


def register(tool: ToolRegistrar, locations: LocationService) -> None:

    @tool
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
        return ok(await locations.list(name_contains))

    @tool
    async def cvcue_get_location(
        location_id: Annotated[int, Field(description="Location id (from cvcue_list_locations)")],
    ) -> dict:
        """Get one location with its path and direct children."""
        return ok(await locations.get(location_id))

    @tool
    async def cvcue_create_location(
        *,
        name: Annotated[str, Field(description="Name of the new location")],
        parent_id: Annotated[int, Field(description="Parent location id (folders only can hold children)")],
        location_type: Annotated[str, Field(description=(
            "'folderlocation' (campus/building) or 'floorlocation'"
        ))] = "folderlocation",
        timezone_id: Annotated[str, Field(description=(
            "Java timezone id, e.g. 'America/Los_Angeles'. Folders only: CV-CUE makes floors inherit the "
            "parent folder's timezone"
        ))] = "UTC",
        venue_id: Annotated[str | None, Field(description="Optional venue id / label")] = None,
        confirm_token: Annotated[str | None, Field(description=CONFIRM_HELP)] = None,
    ) -> dict:
        """Create a folder or floor location under a parent. Requires CVCUE_ENABLE_WRITES=true."""
        return ok(*await locations.create(
            name, parent_id=parent_id, location_type=location_type, timezone_id=timezone_id,
            venue_id=venue_id, confirm_token=confirm_token,
        ))

    @tool
    async def cvcue_delete_location(
        *,
        location_id: Annotated[int, Field(description="Location id to delete — its child locations are deleted too")],
        confirm: Annotated[bool, Field(description="Must be true to proceed")] = False,
        confirm_token: Annotated[str | None, Field(description=CONFIRM_HELP)] = None,
    ) -> dict:
        """
        Delete a location AND all of its child locations. Irreversible.
        Requires CVCUE_ENABLE_WRITES=true and confirm=true.
        """
        return ok(*await locations.delete(location_id, confirm=confirm, confirm_token=confirm_token))
