"""Troubleshooting and network health tools."""

from typing import Annotated, Literal

from pydantic import Field

from ....application.troubleshooting import TroubleshootingService
from ..params import Hours, LocationScope, PageSize, Start
from ..toolkit import Toolbox


def register(toolbox: Toolbox, troubleshooting: TroubleshootingService) -> None:
    tool = toolbox.group("Troubleshooting")

    @tool("Show network health")
    async def cvcue_network_health(
        location_id: Annotated[int | None, Field(description="Location to analyse (children are broken out)")] = None,
        hours: Hours = 24,
        ssid: Annotated[list[str] | None, Field(description="Limit to SSID(s)")] = None,
    ) -> dict:
        """
        Key network health metrics for a location and each child location:
        connectivity success (association/auth/DHCP/DNS failures), performance
        (latency, retries, coverage, data rate), application experience and
        infrastructure health — the CV-CUE "Network Health" dashboard.
        """
        return await troubleshooting.network_health(location_id, hours, ssid)

    @tool("Show application health")
    async def cvcue_application_health(
        location_id: LocationScope = None,
        hours: Hours = 24,
        ssid: Annotated[str | None, Field(description="Limit to one SSID")] = None,
        category: Annotated[Literal["ANY", "VOIP", "TCP"], Field(description="Kind of application")] = "ANY",
    ) -> dict:
        """
        Users' experience of each monitored application (Teams, Zoom, web...): time with
        good and bad experience, average percentage of bad time and client count, worst first.
        """
        return await troubleshooting.application_health(location_id, hours, ssid=ssid, category=category)

    @tool("Show connectivity tests")
    async def cvcue_connectivity_tests(
        location_id: LocationScope = None,
        hours: Hours = 24,
        limit: Annotated[int, Field(description="Max tests listed", ge=1, le=200)] = 50,
    ) -> dict:
        """
        Results of client connectivity tests, where an AP acts as a client of another AP:
        totals by result, failures by SSID, and the newest tests with their measurements
        (AAA/DHCP/DNS/gateway latency, VoIP quality, throughput). Reads past results only;
        it doesn't start a test. truncated=true means some tests in the window may be missing.
        """
        return await troubleshooting.connectivity_tests(location_id, hours, limit)

    @tool("List client connection events")
    async def cvcue_client_events(
        *,
        mac_address: Annotated[str | None, Field(description="Limit to one client MAC")] = None,
        event_type: Annotated[list[str] | None, Field(description=(
            "Any of Failure, Success, Intermediate (default: Failure)"
        ))] = None,
        location_id: LocationScope = None,
        hours: Hours = 24,
        ssid: Annotated[str | None, Field(description="SSID name pattern")] = None,
        ap_name: Annotated[str | None, Field(description="AP name pattern")] = None,
        start: Start = 0,
        page_size: PageSize = 100,
    ) -> dict:
        """
        Client connection event logs reported by APs (association, authentication,
        DHCP, DNS, roaming...) — defaults to failures in the last 24h.
        """
        return await troubleshooting.client_events(
            mac_address=mac_address, event_type=event_type, location_id=location_id, hours=hours,
            ssid=ssid, ap_name=ap_name, start=start, page_size=page_size,
        )

    @tool("Read device logs")
    async def cvcue_device_logs(
        location_id: LocationScope = None,
        start: Start = 0,
        page_size: PageSize = 100,
    ) -> dict:
        """Consolidated AP/device event logs (reboots, crashes, config, upgrades), newest first."""
        return await troubleshooting.device_logs(location_id, start, page_size)

    @tool("Troubleshoot client")
    async def cvcue_troubleshoot_client(
        mac_address: Annotated[str, Field(description="Client MAC address")],
        hours: Hours = 24,
    ) -> dict:
        """
        One-shot client troubleshooting: current client record, recent associations,
        connection logs, failure events and CV-CUE inferences (root-cause hints) for
        a client MAC. Sections that fail (e.g. permissions) are reported inline.
        """
        return await troubleshooting.client_report(mac_address, hours)
