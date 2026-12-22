"""Wireless client tools."""

from typing import Annotated

from pydantic import Field

from ....application.clients import ClientService
from ....application.outcome import Outcome
from ..params import Confirm, ConfirmToken, LocationScope, PageSize, Start
from ..toolkit import Effect, Toolbox


def register(toolbox: Toolbox, clients: ClientService) -> None:
    tool = toolbox.group("Clients")

    @tool("List clients")
    async def cvcue_list_clients(
        *,
        location_id: LocationScope = None,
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
        start: Start = 0,
        page_size: PageSize = 50,
    ) -> dict:
        """
        List Wi-Fi clients (GET /clients) with SSID, AP, signal, protocol, data
        rates, IP, username and OS. Defaults to currently active clients.

        CV-CUE's client list includes devices its WIPS sensors only overhear
        (group EXTERNAL, usually neighbours). Each row has `group`; pass
        group='AUTHORIZED' or use cvcue_client_health_summary for your own clients.
        """
        return await clients.list(
            location_id=location_id, active=active, ssid=ssid, associated_ap=associated_ap,
            username=username, os_type=os_type, group=group, start=start, page_size=page_size,
        )

    @tool("Find client")
    async def cvcue_find_client(
        query: Annotated[str, Field(description="Client MAC, IP address, username or device name")],
    ) -> dict:
        """
        Find a client by MAC, IP, username or device name (active or recently seen).
        Tries the most specific field first and returns all matches.
        """
        return await clients.find(query)

    @tool("Summarize client health")
    async def cvcue_client_health_summary(
        location_id: LocationScope = None,
    ) -> dict:
        """
        Rollup of clients connected to your managed APs: totals by SSID, AP,
        protocol/band, OS, vendor and signal-quality bucket, plus clients with poor
        performance. Devices the WIPS sensors only overhear are counted separately
        (`detected_not_connected`, by WIPS group) and left out of the breakdowns.
        truncated=true means there were more records than could be read (10000).
        """
        return await clients.health_summary(location_id)

    @tool("Show client association history")
    async def cvcue_client_association_history(
        mac_address: Annotated[str, Field(description="Client MAC address")],
    ) -> dict:
        """Recent associations for a client (which APs/SSIDs it joined and when)."""
        return await clients.association_history(mac_address)

    @tool("Disconnect client", Effect.DESTRUCTIVE)
    async def cvcue_disconnect_client(
        *,
        mac_address: Annotated[str, Field(description="Client MAC address to disconnect")],
        confirm: Confirm = False,
        confirm_token: ConfirmToken = None,
    ) -> Outcome:
        """
        Force-disconnect (deauthenticate) a wireless client. The client may reconnect.
        Requires writes to be enabled for this connection, and confirm=true.
        """
        return await clients.disconnect(mac_address, confirm=confirm, confirm_token=confirm_token)
