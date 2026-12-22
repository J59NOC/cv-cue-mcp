"""Managed access point (Arista AP) tools."""

from typing import Annotated

from pydantic import Field

from ....application.access_points import AccessPointService
from ....application.outcome import Outcome
from ..params import Confirm, ConfirmToken, LocationScope, PageSize, Start
from ..toolkit import Effect, Toolbox


def register(toolbox: Toolbox, aps: AccessPointService) -> None:
    tool = toolbox.group("Access points")

    @tool("List access points")
    async def cvcue_list_aps(
        *,
        location_id: LocationScope = None,
        active: Annotated[bool | None, Field(description="true = online, false = offline")] = None,
        name: Annotated[list[str] | None, Field(description="AP name(s)")] = None,
        model: Annotated[list[str] | None, Field(description="Model(s), e.g. ['C-360']")] = None,
        software_version: Annotated[list[str] | None, Field(description="Firmware version(s)")] = None,
        start: Start = 0,
        page_size: PageSize = 50,
        include_radios: Annotated[bool, Field(description="Include per-radio details")] = False,
    ) -> dict:
        """
        List managed Arista APs (GET /manageddevices/aps) with status, model,
        firmware, IP, location and client count. Use cvcue_ap_health_summary for
        fleet-wide rollups and cvcue_get_ap for one AP.
        """
        return await aps.list(
            location_id=location_id, active=active, name=name, model=model,
            software_version=software_version, start=start, page_size=page_size,
            include_radios=include_radios,
        )

    @tool("Get access point")
    async def cvcue_get_ap(
        mac_or_name: Annotated[str, Field(description="AP MAC address or exact AP name")],
    ) -> dict:
        """Get full details for one managed AP (radios, wired interfaces, mesh, health) by MAC or name."""
        return await aps.get(mac_or_name)

    @tool("Summarize AP health")
    async def cvcue_ap_health_summary(
        location_id: LocationScope = None,
    ) -> dict:
        """
        Fleet health rollup for managed APs: online/offline counts, breakdown by
        model, firmware, upgrade/config-push status, plus lists of offline APs and
        APs with problems (crashed in the last 7 days, low power, tunnels down,
        missing VLANs, config errors).
        """
        return await aps.health_summary(location_id)

    @tool("List radios")
    async def cvcue_list_radios(
        location_id: LocationScope = None,
        ap_name: Annotated[list[str] | None, Field(description="Filter by AP name(s)")] = None,
        active: Annotated[bool | None, Field(description="Only active/inactive radios")] = None,
        start: Start = 0,
        page_size: PageSize = 100,
    ) -> dict:
        """
        List Wi-Fi radios across managed APs (channel, width, tx power, noise,
        RF utilization, client count) — the RF view for channel/power analysis.
        """
        return await aps.list_radios(
            location_id=location_id, ap_name=ap_name, active=active, start=start, page_size=page_size,
        )

    @tool("Reboot access points", Effect.DESTRUCTIVE)
    async def cvcue_reboot_aps(
        *,
        mac_addresses: Annotated[list[str], Field(description="MAC addresses of the APs to reboot")],
        confirm: Confirm = False,
        confirm_token: ConfirmToken = None,
    ) -> Outcome:
        """
        Reboot one or more managed APs (clients will be disconnected).
        Requires writes to be enabled for this connection, and confirm=true.
        """
        return await aps.reboot(mac_addresses, confirm=confirm, confirm_token=confirm_token)
