"""Switch and wired host tools."""

from ....application.wired import WiredService
from ..params import LocationScope, PageSize, Start
from ..toolkit import Toolbox


def register(toolbox: Toolbox, wired: WiredService) -> None:
    tool = toolbox.group("Wired")

    @tool("List switches")
    async def cvcue_list_switches(
        location_id: LocationScope = None,
        start: Start = 0,
        page_size: PageSize = 50,
    ) -> dict:
        """
        List switches discovered via AP uplinks (LLDP): name, vendor, chassis id,
        number of APs/clients behind each, AP distribution by PoE and link speed.
        """
        return await wired.list_switches(location_id, start, page_size)

    @tool("List wired clients")
    async def cvcue_list_wired_clients(
        location_id: LocationScope = None,
        start: Start = 0,
        page_size: PageSize = 50,
    ) -> dict:
        """List wired hosts seen on AP LAN ports (MAC, IP, VLAN, port, auth status, traffic)."""
        return await wired.list_clients(location_id, start, page_size)
