"""Troubleshooting and network health tools."""

from typing import Annotated, Literal

from pydantic import Field

from ....application.troubleshooting import TroubleshootingService
from ..toolkit import ToolRegistrar, ok


def register(tool: ToolRegistrar, troubleshooting: TroubleshootingService) -> None:

    @tool
    async def cvcue_network_health(
        location_id: Annotated[int | None, Field(description="Location to analyse (children are broken out)")] = None,
        hours: Annotated[float, Field(description="Look-back window in hours (default 24)")] = 24,
        ssid: Annotated[list[str] | None, Field(description="Limit to SSID(s)")] = None,
    ) -> dict:
        """
        Key network health metrics for a location and each child location:
        connectivity success (association/auth/DHCP/DNS failures), performance
        (latency, retries, coverage, data rate), application experience and
        infrastructure health — the CV-CUE "Network Health" dashboard.
        """
        return ok(await troubleshooting.network_health(location_id, hours, ssid))

    @tool
    async def cvcue_application_health(
        location_id: Annotated[int | None, Field(description="Scope to a location subtree")] = None,
        hours: Annotated[float, Field(description="Look-back window in hours (default 24)")] = 24,
        ssid: Annotated[str | None, Field(description="Limit to one SSID")] = None,
        category: Annotated[Literal["ANY", "VOIP", "TCP"], Field(description="Kind of application")] = "ANY",
    ) -> dict:
        """
        Users' experience of each monitored application (Teams, Zoom, web...): time with
        good and bad experience, average percentage of bad time and client count, worst first.
        """
        return ok(await troubleshooting.application_health(location_id, hours, ssid=ssid, category=category))

    @tool
    async def cvcue_connectivity_tests(
        location_id: Annotated[int | None, Field(description="Scope to a location subtree")] = None,
        hours: Annotated[float, Field(description="Look-back window in hours (default 24)")] = 24,
        limit: Annotated[int, Field(description="Max tests listed (default 50, max 200)")] = 50,
    ) -> dict:
        """
        Results of client connectivity tests, where an AP acts as a client of another AP:
        totals by result, failures by SSID, and the newest tests with their measurements
        (AAA/DHCP/DNS/gateway latency, VoIP quality, throughput). Reads past results only;
        it doesn't start a test. truncated=true means some tests in the window may be missing.
        """
        return ok(await troubleshooting.connectivity_tests(location_id, hours, limit))

    @tool
    async def cvcue_client_events(
        *,
        mac_address: Annotated[str | None, Field(description="Limit to one client MAC")] = None,
        event_type: Annotated[list[str] | None, Field(description=(
            "Any of Failure, Success, Intermediate (default: Failure)"
        ))] = None,
        location_id: Annotated[int | None, Field(description="Scope to a location subtree")] = None,
        hours: Annotated[float, Field(description="Look-back window in hours (default 24)")] = 24,
        ssid: Annotated[str | None, Field(description="SSID name pattern")] = None,
        ap_name: Annotated[str | None, Field(description="AP name pattern")] = None,
        start: Annotated[int, Field(description="0-based record offset")] = 0,
        page_size: Annotated[int, Field(description="Records per page (max 500)")] = 100,
    ) -> dict:
        """
        Client connection event logs reported by APs (association, authentication,
        DHCP, DNS, roaming...) — defaults to failures in the last 24h.
        """
        return ok(await troubleshooting.client_events(
            mac_address=mac_address, event_type=event_type, location_id=location_id, hours=hours,
            ssid=ssid, ap_name=ap_name, start=start, page_size=page_size,
        ))

    @tool
    async def cvcue_device_logs(
        location_id: Annotated[int | None, Field(description="Scope to a location subtree")] = None,
        start: Annotated[int, Field(description="0-based record offset")] = 0,
        page_size: Annotated[int, Field(description="Records per page (max 500)")] = 100,
    ) -> dict:
        """Consolidated AP/device event logs (reboots, crashes, config, upgrades), newest first."""
        return ok(await troubleshooting.device_logs(location_id, start, page_size))

    @tool
    async def cvcue_troubleshoot_client(
        mac_address: Annotated[str, Field(description="Client MAC address")],
        hours: Annotated[float, Field(description="Look-back window in hours (default 24)")] = 24,
    ) -> dict:
        """
        One-shot client troubleshooting: current client record, recent associations,
        connection logs, failure events and CV-CUE inferences (root-cause hints) for
        a client MAC. Sections that fail (e.g. permissions) are reported inline.
        """
        return ok(await troubleshooting.client_report(mac_address, hours))
