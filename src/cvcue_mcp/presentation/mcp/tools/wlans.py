"""SSID profile (WLAN) tools."""

from typing import Annotated

from pydantic import Field

from ....application.outcome import Outcome
from ....application.wlans import WlanService
from ..params import Confirm, ConfirmToken, LocationScope
from ..toolkit import Effect, Toolbox


def register(toolbox: Toolbox, wlans: WlanService) -> None:
    tool = toolbox.group("SSIDs")

    @tool("List SSID profiles")
    async def cvcue_list_ssids(
        *,
        location_id: Annotated[int | None, Field(description="Location context (defaults to root)")] = None,
        include_subtree: Annotated[bool, Field(description="Also return profiles defined at child locations")] = True,
    ) -> dict:
        """
        List SSID profiles (WLANs): SSID name, enabled, VLAN, security mode, guest,
        client isolation and where the profile was created. Use cvcue_get_ssid for
        the full configuration.
        """
        return await wlans.list(location_id, include_subtree=include_subtree)

    @tool("Get SSID profile")
    async def cvcue_get_ssid(
        template_id: Annotated[int, Field(description="SSID profile templateId (from cvcue_list_ssids)")],
        location_id: Annotated[int | None, Field(description="Location context")] = None,
    ) -> dict:
        """Full configuration of one SSID profile (security, network, QoS, firewall, portal...)."""
        return await wlans.get(template_id, location_id)

    @tool("Show SSID usage")
    async def cvcue_ssid_usage(
        *,
        location_id: LocationScope = None,
        active_only: Annotated[bool, Field(description="Only SSIDs currently broadcast")] = True,
    ) -> dict:
        """
        Live monitoring data per SSID/WLAN (GET /manageddevices/aps/wlans):
        which SSIDs are broadcast, on which bands, and how many APs/clients use them.
        """
        return await wlans.usage(location_id, active_only=active_only)

    @tool("Delete SSID profile", Effect.DESTRUCTIVE)
    async def cvcue_delete_ssid(
        *,
        template_id: Annotated[int, Field(description="SSID profile templateId to delete")],
        confirm: Confirm = False,
        confirm_token: ConfirmToken = None,
    ) -> Outcome:
        """
        Delete an SSID profile. Fails if the profile is still referenced by a device
        template (check GET /deviceconfiguration/ssidprofiles/{templateid}/references).
        Requires writes to be enabled for this connection, and confirm=true.
        """
        return await wlans.delete(template_id, confirm=confirm, confirm_token=confirm_token)
