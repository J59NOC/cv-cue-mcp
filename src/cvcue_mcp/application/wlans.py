"""SSID profiles (WLANs)."""

from __future__ import annotations

from typing import Any

from ..domain.network.wlans import SsidProfile
from ..domain.safety.write_guard import WriteRequest
from .caller import CurrentCaller
from .outcome import Outcome
from .paging import rows_of
from .write_gate import WriteGate

PROFILES = "/deviceconfiguration/ssidprofiles"


class WlanService:
    def __init__(self, caller: CurrentCaller, gate: WriteGate) -> None:
        self._caller = caller
        self._gate = gate

    async def list(self, location_id: int | None, *, include_subtree: bool) -> dict:
        data = await self._caller().gateway.get(
            PROFILES, params={"locationid": location_id, "fetchSubTreeTemplates": include_subtree})
        rows = [SsidProfile(p).summary() for p in (data or []) if isinstance(p, dict)]
        return {"count": len(rows), "ssid_profiles": rows}

    async def get(self, template_id: int, location_id: int | None) -> Any:
        return await self._caller().gateway.get(f"{PROFILES}/{template_id}", params={"locationid": location_id})

    async def usage(self, location_id: int | None, *, active_only: bool) -> dict:
        rows = rows_of(await self._caller().gateway.get(
            "/manageddevices/aps/wlans", params={"locationid": location_id, "active": active_only or None}))
        return {"count": len(rows), "wlans": rows}

    async def delete(self, template_id: int, *, confirm: bool, confirm_token: str | None) -> Outcome:
        self._gate.require_enabled()
        self._gate.require_confirm("Refusing to delete without confirm=true.", confirm=confirm)
        request = WriteRequest("delete_ssid", "DELETE", f"{PROFILES}/{template_id}")
        return Outcome(await self._gate.send(request, confirm_token), f"Deleted SSID profile {template_id}")
