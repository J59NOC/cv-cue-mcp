"""Browse and change the location hierarchy."""

from __future__ import annotations

from typing import Any

from ..domain.errors import DomainError, NotFoundError
from ..domain.network.locations import FLOOR, FOLDER, LocationTree, find_created, loc_id, location_ref
from ..domain.safety.write_guard import WriteRequest
from .caller import CurrentCaller
from .outcome import Outcome
from .ports import CvcueGateway
from .write_gate import WriteGate


async def _load_tree(gateway: CvcueGateway) -> LocationTree:
    return LocationTree(await gateway.get("/locations/tree"))


class LocationService:
    def __init__(self, caller: CurrentCaller, gate: WriteGate) -> None:
        self._caller = caller
        self._gate = gate

    async def list(self, name_contains: str | None) -> dict:
        tree = await _load_tree(self._caller().gateway)
        rows = tree.matching(name_contains) if name_contains else tree.locations
        return {"rootLocationId": tree.root_id, "count": len(rows), "locations": rows}

    async def get(self, location_id: int) -> dict:
        tree = await _load_tree(self._caller().gateway)
        match = tree.find(location_id)
        if match is None:
            raise NotFoundError(f"Location {location_id} not found")
        children = [{"id": c["id"], "name": c["name"], "type": c["type"]} for c in tree.children_of(location_id)]
        return {**match, "children": children}

    async def create(self, name: str, *, parent_id: int, location_type: str, timezone_id: str,
                     venue_id: str | None, confirm_token: str | None) -> Outcome:
        self._gate.require_enabled()
        if location_type not in (FOLDER, FLOOR):
            raise DomainError(f"location_type must be '{FOLDER}' or '{FLOOR}'")
        child: dict[str, Any] = {
            "type": location_type,
            "name": name,
            "timezoneId": timezone_id,
            "venueId": venue_id or "",
        }
        if location_type == FOLDER:
            child["children"] = []
        # POST /locations takes the PARENT folder with the new location(s) under `children`
        body = {"type": FOLDER, "id": location_ref(parent_id), "children": [child]}
        echo = await self._gate.send(WriteRequest("create_location", "POST", "/locations", body), confirm_token)
        created = await self._locate_created(self._caller().gateway, echo, parent_id, name, location_type)
        if created is None:
            return Outcome(echo, f"Created {location_type} '{name}' under {parent_id} (new id not found in response)")
        return Outcome(created, f"Created {location_type} '{name}' (id {created['id']}) under {parent_id}")

    @staticmethod
    async def _locate_created(gateway: CvcueGateway, echo: Any, parent_id: int, name: str,
                              location_type: str) -> dict | None:
        """The API echoes a tree (the parent, or the whole tree from the root); find what we made."""
        if node := find_created(echo, parent_id, name, location_type):
            new_id, timezone = loc_id(node.get("id")), node.get("timezoneId")
        else:
            try:
                node = (await _load_tree(gateway)).newest_child(parent_id, name, location_type)
            except DomainError:       # it is created: failing now would invite a second attempt
                node = None
            if not node:
                return None
            new_id, timezone = node["id"], node["timezone"]
        return {
            "id": new_id,
            "name": node.get("name"),
            "type": node.get("type"),
            "parentId": parent_id,
            "timezone": timezone,
            "venueId": node.get("venueId") or None,
        }

    async def delete(self, location_id: int, *, confirm: bool, confirm_token: str | None) -> Outcome:
        self._gate.require_enabled()
        self._gate.require_confirm(
            "Refusing to delete without confirm=true (child locations are deleted too).", confirm=confirm)
        request = WriteRequest("delete_location", "DELETE", "/locations", location_ref(location_id))
        result = await self._gate.send(request, confirm_token)
        return Outcome(result, f"Deleted location {location_id}")
