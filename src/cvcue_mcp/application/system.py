"""Session and server information."""

from __future__ import annotations

import logging
from typing import Any

from ..domain.network.locations import loc_id
from .ports import CvcueGateway, GatewayProvider
from .write_gate import WriteGate

log = logging.getLogger(__name__)


class SystemService:
    def __init__(self, gateway: GatewayProvider, gate: WriteGate) -> None:
        self._gateway = gateway
        self._gate = gate

    async def session_info(self) -> dict:
        gateway = self._gateway()
        session = await gateway.get("/session")
        version = await gateway.get("/system/version")
        s = session if isinstance(session, dict) else {}
        return {
            "base_url": gateway.base_url,
            "server_version": version,
            "loginId": s.get("loginId"),
            "role": s.get("role"),
            "customerId": s.get("customerId"),
            "timeZone": s.get("timeZone"),
            "sessionTimeoutSec": s.get("timeout"),
            "allowedLocations": [
                {"id": loc_id(a.get("id") or a), "name": a.get("name")} if isinstance(a, dict) else a
                for a in (s.get("allowedLocations") or [])
            ],
            "writes_enabled": self._gate.enabled,
        }

    async def server_info(self) -> dict:
        gateway = self._gateway()
        data: dict[str, Any] = {"version": await gateway.get("/system/version")}
        modules = await gateway.get("/modules")
        if isinstance(modules, dict):
            data["module_versions"] = {
                m: max((int(v["version"]) for v in vs if str(v.get("version", "")).isdigit()), default=None)
                for m, vs in modules.items() if isinstance(vs, list)
            }
        data["health"] = await self._optional(gateway, "/system/health")
        data["timestamp"] = await self._optional(gateway, "/system/timestamp")
        return data

    @staticmethod
    async def _optional(gateway: CvcueGateway, path: str) -> Any:
        """Some keys lack the permission for these; say so in place."""
        try:
            return await gateway.get(path)
        except Exception as exc:
            log.debug("GET %s unavailable", path, exc_info=True)
            return f"unavailable: {exc}"[:200]
