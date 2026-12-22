"""The location hierarchy: folders (campus, building) that contain floors."""

from __future__ import annotations

import json
from typing import Any

FOLDER, FLOOR = "folderlocation", "floorlocation"


def loc_id(value: Any) -> Any:
    """Flatten CV-CUE LocationId objects ({"type":"locallocationid","id":5}) to the int id."""
    if isinstance(value, dict) and "id" in value:
        return value["id"] if "childId" not in value else f"{value['id']}:{value['childId']}"
    if isinstance(value, str) and value.startswith("{"):
        try:
            return loc_id(json.loads(value))
        except ValueError:
            return value
    return value


def with_flat_location(record: dict, *fields: str) -> dict:
    """The same record with its location id fields (default: locationId) flattened."""
    names = fields or ("locationId",)
    return {k: loc_id(v) if k in names else v for k, v in record.items()}


def location_ref(location_id: int) -> dict[str, Any]:
    """The LocationId object CV-CUE expects in request bodies."""
    return {"type": "locallocationid", "id": location_id}


def _numeric(value: Any) -> int:
    return value if isinstance(value, int) else -1


def flatten_tree(tree: dict) -> list[dict]:
    """Turn GET /locations/tree into a flat list with full path names."""
    raw = {loc_id(k): v for k, v in (tree.get("locations") or {}).items()}
    names = {lid: v.get("name", "") for lid, v in raw.items()}
    parents = {lid: loc_id(v.get("parentId")) for lid, v in raw.items()}

    def path_of(lid: Any) -> str:
        parts, seen = [], set()
        while lid is not None and lid in names and lid not in seen:
            seen.add(lid)
            parts.append(names[lid])
            lid = parents.get(lid)
        return " / ".join(reversed(parts))

    out = []
    for lid, v in raw.items():
        out.append({
            "id": lid,
            "name": v.get("name"),
            "type": v.get("type"),
            "parentId": parents.get(lid),
            "path": path_of(lid),
            "timezone": v.get("timezoneId"),
            **({"tag": v["locationTag"]} if v.get("locationTag") else {}),
            **({"venueId": v["venueId"]} if v.get("venueId") else {}),
            **({"default": True} if v.get("defaultLocation") else {}),
        })
    out.sort(key=lambda r: r["path"])
    return out


def find_created(node: Any, parent_id: int, name: str, location_type: str) -> dict | None:
    """Find the newest child named `name` under `parent_id` anywhere in a POST /locations echo."""
    if not isinstance(node, dict):
        return None
    kids = [c for c in (node.get("children") or []) if isinstance(c, dict)]
    if loc_id(node.get("id")) == parent_id:
        hits = [c for c in kids if c.get("name") == name and c.get("type") == location_type]
        if hits:
            return max(hits, key=lambda c: _numeric(loc_id(c.get("id"))))
    for c in kids:
        if found := find_created(c, parent_id, name, location_type):
            return found
    return None


class LocationTree:
    """The whole hierarchy, as returned by GET /locations/tree."""

    def __init__(self, raw: Any) -> None:
        tree = raw if isinstance(raw, dict) else {}
        self.root_id = loc_id(tree.get("rootLocationId"))
        self.locations = flatten_tree(tree)

    def matching(self, text: str) -> list[dict]:
        q = text.lower()
        return [loc for loc in self.locations if q in (loc["path"] or "").lower()]

    def find(self, location_id: int) -> dict | None:
        return next((loc for loc in self.locations if loc["id"] == location_id), None)

    def children_of(self, location_id: int) -> list[dict]:
        return [loc for loc in self.locations if loc["parentId"] == location_id]

    def newest_child(self, parent_id: int, name: str, location_type: str) -> dict | None:
        """CV-CUE allows siblings with the same name; the highest id is the latest one."""
        hits = [loc for loc in self.children_of(parent_id) if loc["name"] == name and loc["type"] == location_type]
        return max(hits, key=lambda loc: _numeric(loc["id"]), default=None)
