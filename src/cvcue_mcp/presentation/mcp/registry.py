"""Builds the use cases for a caller and exposes them as MCP tools."""

from __future__ import annotations

from ...application.access_points import AccessPointService
from ...application.api_explorer import ApiExplorerService
from ...application.caller import CurrentCaller
from ...application.clients import ClientService
from ...application.endpoint_notes import EndpointNotesService
from ...application.events import EventService
from ...application.locations import LocationService
from ...application.ports import CatalogProvider
from ...application.system import SystemService
from ...application.troubleshooting import TroubleshootingService
from ...application.wips import WipsService
from ...application.wired import WiredService
from ...application.wlans import WlanService
from ...application.write_gate import WriteGate
from ...config.tools import ToolSettings
from .results import ResultRenderer
from .toolkit import Toolbox
from .tools import (
    access_points,
    api_explorer,
    clients,
    endpoint_notes,
    events,
    locations,
    system,
    troubleshooting,
    wips,
    wired,
    wlans,
)


def build_toolbox(caller: CurrentCaller, catalog: CatalogProvider, settings: ToolSettings) -> Toolbox:
    """The tools every server has. A server may add its own before calling server.create_mcp()."""
    toolbox = Toolbox(ResultRenderer(redact_secrets=settings.redact_secrets))
    gate = WriteGate(caller)
    system.register(toolbox, SystemService(caller, gate))
    locations.register(toolbox, LocationService(caller, gate))
    access_points.register(toolbox, AccessPointService(caller, gate))
    clients.register(toolbox, ClientService(caller, gate))
    wlans.register(toolbox, WlanService(caller, gate))
    events.register(toolbox, EventService(caller))
    wips.register(toolbox, WipsService(caller))
    troubleshooting.register(toolbox, TroubleshootingService(caller))
    wired.register(toolbox, WiredService(caller))
    api_explorer.register(toolbox, ApiExplorerService(caller, gate, catalog, settings.max_response_chars))
    endpoint_notes.register(toolbox, EndpointNotesService(caller, catalog))
    return toolbox
