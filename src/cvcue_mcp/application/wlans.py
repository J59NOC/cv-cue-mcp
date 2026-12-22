"""SSID profiles (WLANs)."""

from __future__ import annotations

from typing import Any

from ..domain.network.wlans import SsidProfile
from .outcome import Outcome
from .paging import rows_of
from .ports import GatewayProvider
from .write_gate import WriteGate

PROFILES = "/deviceconfiguration/ssidprofiles"


class WlanService:
    def __init__(self, gateway: GatewayProvider, gate: WriteGate) -> None:
        self._gateway = gateway
        self._gate = gate

    async def list(self, location_id: int | None, *, include_subtree: bool) -> dict:
        data = await self._gateway().get(
            PROFILES, params={"locationid": location_id, "fetchSubTreeTemplates": include_subtree})
        rows = [SsidProfile(p).summary() for p in (data or []) if isinstance(p, dict)]
        return {"count": len(rows), "ssid_profiles": rows}

    async def get(self, template_id: int, location_id: int | None) -> Any:
        return await self._gateway().get(f"{PROFILES}/{template_id}", params={"locationid": location_id})

    async def usage(self, location_id: int | None, *, active_only: bool) -> dict:
        rows = rows_of(await self._gateway().get(
            "/manageddevices/aps/wlans", params={"locationid": location_id, "active": active_only or None}))
        return {"count": len(rows), "wlans": rows}

    async def delete(self, template_id: int, *, confirm: bool, confirm_token: str | None) -> Outcome:
        self._gate.require_enabled()
        self._gate.require_confirm("Refusing to delete without confirm=true.", confirm=confirm)
        path = f"{PROFILES}/{template_id}"
        self._gate.authorize("delete_ssid", {"DELETE": path}, confirm_token)
        return Outcome(await self._gateway().delete(path), f"Deleted SSID profile {template_id}")
