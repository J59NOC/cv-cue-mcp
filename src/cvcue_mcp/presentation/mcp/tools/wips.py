"""WIPS (rogue AP) tools."""

from typing import Annotated, Literal

from pydantic import Field

from ....application.wips import WipsService
from ..params import LocationScope, PageSize, Start
from ..toolkit import Toolbox


def register(toolbox: Toolbox, wips: WipsService) -> None:
    tool = toolbox.group("WIPS")

    @tool("List detected APs")
    async def cvcue_list_rogue_aps(
        *,
        group: Annotated[Literal["ROGUE", "EXTERNAL", "UNCATEGORIZED", "AUTHORIZED"], Field(
            description="Classification")] = "ROGUE",
        location_id: LocationScope = None,
        active_only: Annotated[bool, Field(description="Only APs currently seen on the air")] = True,
        start: Start = 0,
        page_size: PageSize = 50,
    ) -> dict:
        """
        List APs detected by CV-CUE WIPS sensors by classification (rogue, external
        neighbor, uncategorized, authorized) with SSIDs, vendor, signal and clients.
        """
        return await wips.list(
            group, location_id=location_id, active_only=active_only, start=start, page_size=page_size,
        )

    @tool("Summarize rogue APs")
    async def cvcue_rogue_ap_summary(
        location_id: LocationScope = None,
    ) -> dict:
        """
        WIPS overview: number of detected (non-managed) APs per classification,
        rogue APs with associated clients, top vendors and top SSIDs among rogues.
        """
        return await wips.rogue_summary(location_id)
