"""Session and server information."""

from __future__ import annotations

import logging
from typing import Any

from ..domain.errors import DomainError
from ..domain.network.audit import mentions, parse_audit_log
from ..domain.network.locations import loc_id
from ..domain.network.timestamps import TimeWindow
from .caller import CurrentCaller
from .ports import CvcueGateway
from .write_gate import WriteGate

log = logging.getLogger(__name__)

_MAX_AUDIT_ENTRIES = 500


class SystemService:
    def __init__(self, caller: CurrentCaller, gate: WriteGate) -> None:
        self._caller = caller
        self._gate = gate

    async def session_info(self) -> dict:
        gateway = self._caller().gateway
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
        gateway = self._caller().gateway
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

    async def audit_log(self, hours: float, *, text: str | None, limit: int) -> dict:
        window = TimeWindow.last_hours(hours)
        entries = parse_audit_log(await self._caller().gateway.get("/system/auditlogs", params={
            "fromtime": window.start_ms, "totime": window.end_ms,
        }))
        matching = [e for e in entries if not text or mentions(e, text)]
        shown = matching[:max(1, min(limit, _MAX_AUDIT_ENTRIES))]
        return {"hours": hours, "total": len(matching), "count": len(shown), "entries": shown}

    @staticmethod
    async def _optional(gateway: CvcueGateway, path: str) -> Any:
        """Some keys lack the permission for these; say so in place."""
        try:
            return await gateway.get(path)
        except DomainError as exc:
            log.debug("GET %s unavailable", path, exc_info=True)
            return f"unavailable: {exc}"[:200]
