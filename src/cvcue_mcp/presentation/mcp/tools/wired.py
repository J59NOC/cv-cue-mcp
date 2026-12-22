"""Switch and wired host tools."""

from typing import Annotated

from pydantic import Field

from ....application.wired import WiredService
from ..toolkit import ToolRegistrar, ok


def register(tool: ToolRegistrar, wired: WiredService) -> None:

    @tool
    async def cvcue_list_switches(
        location_id: Annotated[int | None, Field(description="Scope to a location subtree")] = None,
        start: Annotated[int, Field(description="0-based record offset")] = 0,
        page_size: Annotated[int, Field(description="Records per page (max 500)")] = 50,
    ) -> dict:
        """
        List switches discovered via AP uplinks (LLDP): name, vendor, chassis id,
        number of APs/clients behind each, AP distribution by PoE and link speed.
        """
        return ok(await wired.list_switches(location_id, start, page_size))

    @tool
    async def cvcue_list_wired_clients(
        location_id: Annotated[int | None, Field(description="Scope to a location subtree")] = None,
        start: Annotated[int, Field(description="0-based record offset")] = 0,
        page_size: Annotated[int, Field(description="Records per page (max 500)")] = 50,
    ) -> dict:
        """List wired hosts seen on AP LAN ports (MAC, IP, VLAN, port, auth status, traffic)."""
        return ok(await wired.list_clients(location_id, start, page_size))
