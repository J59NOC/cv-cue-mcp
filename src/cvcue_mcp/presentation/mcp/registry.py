"""Builds the use cases on top of a set of ports and exposes them as MCP tools and prompts."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from mcp.server.fastmcp import FastMCP

from ...application.access_points import AccessPointService
from ...application.api_explorer import DEFAULT_MAX_RESPONSE_CHARS, ApiExplorerService
from ...application.clients import ClientService
from ...application.endpoint_notes import EndpointNotesService
from ...application.events import EventService, WipsService
from ...application.locations import LocationService
from ...application.ports import CatalogProvider, GatewayProvider, GuardProvider, NotesProvider
from ...application.system import SystemService
from ...application.troubleshooting import TroubleshootingService
from ...application.wired import WiredService
from ...application.wlans import WlanService
from ...application.write_gate import WriteGate
from . import prompts
from .toolkit import ToolRegistrar
from .tools import (
    access_points,
    api_explorer,
    clients,
    endpoint_notes,
    events,
    locations,
    system,
    troubleshooting,
    wired,
    wlans,
)


@dataclass(frozen=True)
class ToolDependencies:
    """What the tools need. The providers are called once per use, so they can depend on the caller."""

    gateway: GatewayProvider
    writes_enabled: Callable[[], bool]
    guard: GuardProvider
    notes: NotesProvider
    catalog: CatalogProvider
    redact_secrets: bool = True
    max_response_chars: int = DEFAULT_MAX_RESPONSE_CHARS


def register_all(mcp: FastMCP, deps: ToolDependencies) -> ToolRegistrar:
    """Register the tools and prompts every server has. Returns the registrar for adding more."""
    tool = ToolRegistrar(mcp, redact_secrets=deps.redact_secrets)
    gateway, gate = deps.gateway, WriteGate(deps.writes_enabled, deps.guard)
    system.register(tool, SystemService(gateway, gate))
    locations.register(tool, LocationService(gateway, gate))
    access_points.register(tool, AccessPointService(gateway, gate))
    clients.register(tool, ClientService(gateway, gate))
    wlans.register(tool, WlanService(gateway, gate))
    events.register(tool, EventService(gateway), WipsService(gateway))
    troubleshooting.register(tool, TroubleshootingService(gateway))
    wired.register(tool, WiredService(gateway))
    api_explorer.register(tool, ApiExplorerService(gateway, gate, deps.catalog, deps.notes, deps.max_response_chars))
    endpoint_notes.register(tool, EndpointNotesService(deps.catalog, deps.notes))
    prompts.register(mcp)
    return tool
