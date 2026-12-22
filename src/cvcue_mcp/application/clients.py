"""Find, monitor and disconnect Wi-Fi clients."""

from __future__ import annotations

from ..domain.errors import NotFoundError
from ..domain.network.clients import WifiClient, client_health
from ..domain.network.mac import MacAddress
from ..domain.safety.write_guard import WriteRequest
from .caller import CurrentCaller
from .outcome import Outcome
from .paging import fetch_all, fetch_page, page_params, rows_of
from .write_gate import WriteGate

_IPV4_DOTS = 3


class ClientService:
    def __init__(self, caller: CurrentCaller, gate: WriteGate) -> None:
        self._caller = caller
        self._gate = gate

    async def list(self, *, location_id: int | None, active: bool | None, ssid: list[str] | None,
                   associated_ap: list[str] | None, username: list[str] | None, os_type: list[str] | None,
                   group: str | None, start: int, page_size: int) -> dict:
        rows, total = await fetch_page(self._caller().gateway, "/clients", {
            "locationid": location_id, "activestatus": active, "ssid": ssid,
            "associatedap": associated_ap, "username": username, "ostype": os_type,
            "group": group.upper() if group else None,
        }, start, page_size)
        return {"total": total, "start": start, "count": len(rows),
                "clients": [WifiClient(r).summary() for r in rows]}

    async def find(self, query: str) -> dict:
        """Try the most specific field first."""
        gateway = self._caller().gateway
        q = query.strip()
        if MacAddress.is_valid(q):
            attempts = [("macaddress", MacAddress.parse(q))]
        elif ":" in q:
            attempts = [("ipv6addresses", q), ("ipaddress", q)]
        elif q.count(".") == _IPV4_DOTS:
            attempts = [("ipaddress", q)]
        else:
            attempts = [("username", q), ("devicename", q)]
        for field, value in attempts:
            rows = rows_of(await gateway.get("/clients", params={**page_params(0, 25), field: [value]}))
            if rows:
                return {"matched_on": field, "count": len(rows), "clients": [WifiClient(r).summary() for r in rows]}
        raise NotFoundError(f"No client found for '{query}' (searched {', '.join(f for f, _ in attempts)})")

    async def health_summary(self, location_id: int | None) -> dict:
        rows, total = await fetch_all(
            self._caller().gateway, "/clients", {"locationid": location_id, "activestatus": True})
        return {**client_health([WifiClient(r) for r in rows]), "truncated": len(rows) < total}

    async def association_history(self, mac_address: str) -> dict:
        mac = MacAddress.parse(mac_address)
        return {"mac": mac, "associations": await self._caller().gateway.get(f"/clients/{mac}/associationhistory")}

    async def disconnect(self, mac_address: str, *, confirm: bool, confirm_token: str | None) -> Outcome:
        self._gate.require_enabled()
        self._gate.require_confirm("Refusing to disconnect without confirm=true.", confirm=confirm)
        mac = MacAddress.parse(mac_address)
        request = WriteRequest("disconnect_client", "POST", f"/clients/{mac}/disconnectrequest")
        return Outcome(await self._gate.send(request, confirm_token), f"Disconnect requested for {mac}")
