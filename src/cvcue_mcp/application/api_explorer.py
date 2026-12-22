"""Discover and call any CV-CUE API operation."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import quote

from ..domain.catalog.api_catalog import NEEDS_UPLOAD, ApiCatalog
from ..domain.errors import DomainError, NotFoundError, ResponseTooLargeError
from ..domain.safety.redaction import REDACTED, contains_placeholder
from ..domain.safety.write_guard import WriteRequest
from .caller import CurrentCaller
from .outcome import Outcome
from .ports import CatalogProvider
from .write_gate import WriteGate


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


def _done(method: str, path: str, catalog: ApiCatalog | None) -> str:
    deprecated = catalog is not None and catalog.is_deprecated(method, path)
    return f"{method} {path} → OK" + (" (deprecated by Arista)" if deprecated else "")


class ApiExplorerService:
    def __init__(self, caller: CurrentCaller, gate: WriteGate, catalog: CatalogProvider,
                 max_response_chars: int) -> None:
        self._caller = caller
        self._gate = gate
        self._catalog_provider = catalog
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

    async def schema(self, path: str, method: str, ref_depth: int) -> dict:
        catalog = self._catalog()
        described = catalog.describe(method, path, ref_depth)
        if described is None:
            raise NotFoundError(f"{method.upper()} {path} is not in the API spec.",
                                details={"close_matches": catalog.similar_paths(path)[:8]})
        notes = self._caller().notes
        saved = await asyncio.to_thread(notes.list, method.upper(), path) if notes else []
        return {**described, "your_notes": [{"id": n["id"], "note": n["note"]} for n in saved]}

    async def read(self, path: str, *, path_params: dict | None, query_params: dict | None,
                   body: dict | list | None, version: str | None) -> Outcome:
        """GET any endpoint. A few take their filter as a JSON body."""
        resolved, catalog = _resolve_path(path, path_params), self._catalog_provider()
        result = await self._caller().gateway.get(resolved, params=query_params, json=body, version=version)
        if size := self._oversized(result):
            raise ResponseTooLargeError(
                f"GET {resolved} returned {size:,} characters (limit {self._max_chars:,}). Narrow it with "
                "fields=[...], pagesize/startindex, locationid, or modelspecific=false (device templates).",
                details={"response_chars": size, "limit": self._max_chars, "shape": _shape(result)},
            )
        return Outcome(result, _done("GET", resolved, catalog))

    async def write(self, method: str, path: str, *, path_params: dict | None, query_params: dict | None,
                    body: dict | list | str | None, version: str | None, confirm_token: str | None) -> Outcome:
        self._gate.require_enabled()
        if contains_placeholder(body):
            raise DomainError(
                f"Request body contains the {REDACTED} placeholder. Remove those fields or "
                "supply real values — sending the placeholder would overwrite the real secret.",
            )
        resolved, catalog = _resolve_path(path, path_params), self._catalog_provider()
        if catalog and catalog.needs_upload(method, resolved):
            raise DomainError(f"{method} {resolved}: {NEEDS_UPLOAD}")
        result = await self._gate.send(
            WriteRequest("api_write", method, resolved, body, query_params, version), confirm_token)
        message = _done(method, resolved, catalog)
        if size := self._oversized(result):
            # The change is made: an error here would invite a second attempt
            return Outcome({"response_chars": size, "limit": self._max_chars, "shape": _shape(result)},
                           f"{message}. The response was too large to show; this is its shape.")
        return Outcome(result, message)

    def _oversized(self, result: Any) -> int:
        """The size of a result over the limit, else 0."""
        size = len(json.dumps(result, default=str))
        return size if size > self._max_chars else 0
