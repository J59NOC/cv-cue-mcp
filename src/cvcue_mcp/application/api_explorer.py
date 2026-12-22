"""Discover and call any CV-CUE API operation."""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from ..domain.catalog.api_catalog import METHODS, NEEDS_UPLOAD, ApiCatalog
from ..domain.errors import DomainError
from ..domain.safety.redaction import REDACTED, contains_placeholder
from .outcome import Outcome
from .ports import CatalogProvider, GatewayProvider, NotesProvider
from .write_gate import WriteGate

DEFAULT_MAX_RESPONSE_CHARS = 100_000


def _shape(data: Any) -> Any:
    """Small structural preview of an oversized response."""
    if isinstance(data, list):
        first = data[0] if data else None
        return {"type": "list", "length": len(data),
                "item_keys": sorted(first)[:60] if isinstance(first, dict) else type(first).__name__}
    if isinstance(data, dict):
        return {"type": "object", "keys": sorted(data)[:60]}
    return type(data).__name__


def _resolve_path(path: str, path_params: dict | None) -> str:
    resolved = path.strip()
    if "?" in resolved or "#" in resolved:
        # httpx would drop it, so the call sent would differ from the one previewed and approved
        raise DomainError(f"Invalid API path '{resolved}': put the query string in query_params instead.")
    for key, val in (path_params or {}).items():
        # encode so a value can't add path segments or a query string (':' kept for MACs)
        resolved = resolved.replace(f"{{{key}}}", quote(str(val), safe=":"))
    if "{" in resolved:
        raise DomainError(f"Unresolved path placeholders in {resolved} — supply path_params.")
    segments = resolved.split("/")
    if not resolved.startswith("/") or "//" in resolved or any(seg in (".", "..") for seg in segments):
        raise DomainError(
            f"Invalid API path '{resolved}': use a path from cvcue_api_search, e.g. '/manageddevices/aps'.")
    return resolved


class ApiExplorerService:
    def __init__(self, gateway: GatewayProvider, gate: WriteGate, catalog: CatalogProvider, notes: NotesProvider,
                 max_response_chars: int = DEFAULT_MAX_RESPONSE_CHARS) -> None:
        self._gateway = gateway
        self._gate = gate
        self._catalog_provider = catalog
        self._notes = notes
        self._max_chars = max_response_chars

    def _catalog(self) -> ApiCatalog:
        catalog = self._catalog_provider()
        if catalog is None:
            raise DomainError("OpenAPI spec not loaded — check CVCUE_OPENAPI_SPEC.")
        return catalog

    def modules(self) -> dict:
        modules = self._catalog().modules()
        return {
            "total_operations": sum(m["operations"] for m in modules),
            "modules": modules,
            "writes_enabled": self._gate.enabled,
        }

    def search(self, keyword: str, module: str | None, method_filter: str | None, limit: int) -> dict:
        hits = self._catalog().search(keyword, module, method_filter)
        results = hits[: max(1, limit)]
        return {
            "keyword": keyword,
            "matches": len(hits),
            "results": results,
            "note": f"Showing {len(results)} of {len(hits)}. Narrow with module/method_filter.",
        }

    def schema(self, path: str, method: str, ref_depth: int) -> dict:
        catalog = self._catalog()
        described = catalog.describe(method, path, ref_depth)
        if described is None:
            raise DomainError(
                f"{method.upper()} {path} not in spec. Close matches: {catalog.similar_paths(path)[:8]}")
        notes = self._notes()
        saved = notes.list(method.upper(), path) if notes else []
        return {**described, "your_notes": [{"id": n["id"], "note": n["note"]} for n in saved]}

    async def execute(self, method: str, path: str, *, path_params: dict | None, query_params: dict | None,
                      body: dict | list | str | None, version: str | None, confirm_token: str | None) -> Outcome:
        method = method.strip().upper()
        if method.lower() not in METHODS:
            raise DomainError(
                f"Unsupported HTTP method '{method}'. Use one of: {', '.join(m.upper() for m in METHODS)}.")
        is_write = method != "GET"
        if is_write:
            self._gate.require_enabled()
        if contains_placeholder(body):
            raise DomainError(
                f"Request body contains the {REDACTED} placeholder. Remove those fields or "
                "supply real values — sending the placeholder would overwrite the real secret.",
            )
        resolved = _resolve_path(path, path_params)
        catalog = self._catalog_provider()        # None: call it without what the spec knows
        if catalog and catalog.needs_upload(method, resolved):
            raise DomainError(f"{method} {resolved}: {NEEDS_UPLOAD}")
        if is_write:
            self._gate.authorize("api_execute", {
                "method": method, "path": resolved, "query": query_params or {}, "body": body, "version": version,
            }, confirm_token)
        result = await self._gateway().request(method, resolved, params=query_params, json=body, version=version)
        size = len(json.dumps(result, default=str))
        if size > self._max_chars:
            raise DomainError(
                f"{method} {resolved} succeeded but returned {size:,} characters (limit "
                f"{self._max_chars:,}). Narrow it with fields=[...], pagesize/startindex, "
                "locationid, or modelspecific=false (device templates).",
                status=413,
                data={"response_chars": size, "limit": self._max_chars, "shape": _shape(result)},
            )
        deprecated = catalog is not None and catalog.is_deprecated(method, resolved)
        return Outcome(result, f"{method} {resolved} → OK" + (" (deprecated by Arista)" if deprecated else ""))
