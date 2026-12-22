"""Monitor and reboot managed access points."""

from __future__ import annotations

from ..domain.errors import DomainError, NotFoundError
from ..domain.network.access_points import AccessPoint, fleet_health
from ..domain.network.mac import MacAddress
from ..domain.safety.write_guard import WriteRequest
from .caller import CurrentCaller
from .outcome import Outcome
from .paging import fetch_all, fetch_page, page_params, rows_of
from .write_gate import WriteGate

APS = "/manageddevices/aps"


class AccessPointService:
    def __init__(self, caller: CurrentCaller, gate: WriteGate) -> None:
        self._caller = caller
        self._gate = gate

    async def list(self, *, location_id: int | None, active: bool | None, name: list[str] | None,
                   model: list[str] | None, software_version: list[str] | None, start: int, page_size: int,
                   include_radios: bool) -> dict:
        rows, total = await fetch_page(self._caller().gateway, APS, {
            "locationid": location_id, "active": active, "name": name, "model": model,
            "softwareversion": software_version, "fetchradios": include_radios, "sortby": "name",
        }, start, page_size)
        return {"total": total, "start": start, "count": len(rows), "aps": [AccessPoint(r).summary() for r in rows]}

    async def get(self, mac_or_name: str) -> dict:
        params = {
            **page_params(0, 5), "fetchradios": True, "populatewiredinterfaces": True, "populatemeshinfo": True,
        }
        if MacAddress.is_valid(mac_or_name):
            params["macaddress"] = [MacAddress.parse(mac_or_name)]
        else:
            params["name"] = [mac_or_name]
        rows = rows_of(await self._caller().gateway.get(APS, params=params))
        if not rows:
            raise NotFoundError(f"No managed AP matches '{mac_or_name}'")
        return AccessPoint(rows[0]).details()

    async def health_summary(self, location_id: int | None) -> dict:
        rows, total = await fetch_all(self._caller().gateway, APS, {"locationid": location_id, "fetchradios": False})
        return fleet_health([AccessPoint(r) for r in rows], total)

    async def list_radios(self, *, location_id: int | None, ap_name: list[str] | None, active: bool | None,
                          start: int, page_size: int) -> dict:
        rows, total = await fetch_page(self._caller().gateway, f"{APS}/radios", {
            "locationid": location_id, "apname": ap_name, "activestatus": active,
        }, start, page_size)
        return {"total": total, "count": len(rows), "radios": rows}

    async def reboot(self, mac_addresses: list[str], *, confirm: bool, confirm_token: str | None) -> Outcome:
        self._gate.require_enabled()
        self._gate.require_confirm("Refusing to reboot without confirm=true.", confirm=confirm)
        if not mac_addresses:
            raise DomainError("Give at least one AP MAC address to reboot.")
        macs = [MacAddress.parse(m) for m in mac_addresses]
        result = await self._gate.send(WriteRequest("reboot_aps", "POST", f"{APS}/reboot", macs), confirm_token)
        return Outcome(result, f"Reboot requested for {len(macs)} AP(s)")
