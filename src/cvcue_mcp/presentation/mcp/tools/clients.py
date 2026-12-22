"""Wireless client tools."""

from typing import Annotated

from pydantic import Field

from ....application.clients import ClientService
from ..toolkit import CONFIRM_HELP, ToolRegistrar, ok


def register(tool: ToolRegistrar, clients: ClientService) -> None:

    @tool
    async def cvcue_list_clients(
        *,
        location_id: Annotated[int | None, Field(description="Scope to a location subtree")] = None,
        active: Annotated[bool | None, Field(description=(
            "true = currently connected (default), false = disconnected/historic"
        ))] = True,
        ssid: Annotated[list[str] | None, Field(description="SSID name(s)")] = None,
        associated_ap: Annotated[list[str] | None, Field(description="Associated AP name(s)")] = None,
        username: Annotated[list[str] | None, Field(description="802.1X / portal username(s)")] = None,
        os_type: Annotated[list[str] | None, Field(description="OS type(s), e.g. ['iOS', 'Windows']")] = None,
        group: Annotated[str | None, Field(description=(
            "WIPS classification: AUTHORIZED, EXTERNAL (neighbours' devices the sensors overhear), "
            "UNCATEGORIZED, ROGUE, GUEST"
        ))] = None,
        start: Annotated[int, Field(description="0-based record offset")] = 0,
        page_size: Annotated[int, Field(description="Records per page (max 500)")] = 50,
    ) -> dict:
        """
        List Wi-Fi clients (GET /clients) with SSID, AP, signal, protocol, data
        rates, IP, username and OS. Defaults to currently active clients.

        CV-CUE's client list includes devices its WIPS sensors only overhear
        (group EXTERNAL, usually neighbours). Each row has `group`; pass
        group='AUTHORIZED' or use cvcue_client_health_summary for your own clients.
        """
        return ok(await clients.list(
            location_id=location_id, active=active, ssid=ssid, associated_ap=associated_ap,
            username=username, os_type=os_type, group=group, start=start, page_size=page_size,
        ))

    @tool
    async def cvcue_find_client(
        query: Annotated[str, Field(description="Client MAC, IP address, username or device name")],
    ) -> dict:
        """
        Find a client by MAC, IP, username or device name (active or recently seen).
        Tries the most specific field first and returns all matches.
        """
        return ok(await clients.find(query))

    @tool
    async def cvcue_client_health_summary(
        location_id: Annotated[int | None, Field(description="Scope to a location subtree")] = None,
    ) -> dict:
        """
        Rollup of clients connected to your managed APs: totals by SSID, AP,
        protocol/band, OS, vendor and signal-quality bucket, plus clients with poor
        performance. Devices the WIPS sensors only overhear are counted separately
        (`detected_not_connected`, by WIPS group) and left out of the breakdowns.
        truncated=true means there were more records than could be read (10000).
        """
        return ok(await clients.health_summary(location_id))

    @tool
    async def cvcue_client_association_history(
        mac_address: Annotated[str, Field(description="Client MAC address")],
    ) -> dict:
        """Recent associations for a client (which APs/SSIDs it joined and when)."""
        return ok(await clients.association_history(mac_address))

    @tool
    async def cvcue_disconnect_client(
        *,
        mac_address: Annotated[str, Field(description="Client MAC address to disconnect")],
        confirm: Annotated[bool, Field(description="Must be true to proceed")] = False,
        confirm_token: Annotated[str | None, Field(description=CONFIRM_HELP)] = None,
    ) -> dict:
        """
        Force-disconnect (deauthenticate) a wireless client. The client may reconnect.
        Requires CVCUE_ENABLE_WRITES=true and confirm=true.
        """
        return ok(*await clients.disconnect(mac_address, confirm=confirm, confirm_token=confirm_token))
