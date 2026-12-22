"""The CV-CUE REST API as described by its OpenAPI document: browse, search, look up."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from .caveats import caveats_for

NEEDS_UPLOAD = "Needs a file upload, which this server doesn't support. Do it in the CV-CUE web interface."
METHODS = ("get", "post", "put", "patch", "delete")


def resolve_refs(node: Any, spec: dict, depth: int = 0, max_depth: int = 4, seen: tuple = ()) -> Any:
    """Inline #/components/... $refs up to max_depth (cycles and deep nesting are stubbed)."""
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/"):
            name = ref.rsplit("/", 1)[-1]
            if depth >= max_depth or ref in seen:
                return {"$ref": name}
            target: Any = spec
            for part in ref[2:].split("/"):
                target = target.get(part, {}) if isinstance(target, dict) else {}
            return resolve_refs(target, spec, depth + 1, max_depth, (*seen, ref))
        return {k: resolve_refs(v, spec, depth, max_depth, seen) for k, v in node.items()}
    if isinstance(node, list):
        return [resolve_refs(v, spec, depth, max_depth, seen) for v in node]
    return node


def _module_of(path: str, op: dict) -> str:
    tags = op.get("tags") or []
    return tags[0] if tags else path.strip("/").split("/")[0]


def _content_types(message: dict | None) -> list[str]:
    return list((message or {}).get("content") or {})


def _limitation(op: dict) -> str | None:
    """Why cvcue_api_execute can't (fully) serve this operation, or None."""
    body = _content_types(op.get("requestBody"))
    if body and all(t.startswith("multipart/") for t in body):
        return NEEDS_UPLOAD
    returned = [t for code, r in op.get("responses", {}).items() if code.startswith("2") for t in _content_types(r)]
    if "application/zip" in returned:
        return "Returns a file. A binary one is reported by type and size only; download it from CV-CUE instead."
    return None


def _flags(op: dict) -> dict:
    """What to know before choosing this operation. Empty for most."""
    limitation = _limitation(op)
    return {**({"deprecated": True} if op.get("deprecated") else {}),
            **({"limitation": limitation} if limitation else {})}


class ApiCatalog:
    def __init__(self, spec: dict) -> None:
        self._spec = spec
        self._paths: dict[str, dict] = spec.get("paths", {})

    def __contains__(self, operation: tuple[str, str]) -> bool:
        method, path = operation
        return method.lower() in self._paths.get(path, {})

    def _operations(self) -> Iterator[tuple[str, str, dict]]:
        for path, item in self._paths.items():
            for method, op in item.items():
                if method in METHODS and isinstance(op, dict):
                    yield path, method, op

    def _find(self, method: str, path: str) -> dict:
        """The operation behind a path whose {placeholders} may already be filled in; {} if unknown."""
        parts = path.split("/")
        best: tuple[int, dict] = (-1, {})
        for template, item in self._paths.items():
            names = template.split("/")
            if method.lower() not in item or len(names) != len(parts):
                continue
            if all(n == p or n.startswith("{") for n, p in zip(names, parts, strict=True)):
                exact = sum(n == p for n, p in zip(names, parts, strict=True))
                best = max(best, (exact, item[method.lower()]), key=lambda found: found[0])
        return best[1]

    def needs_upload(self, method: str, path: str) -> bool:
        return _limitation(self._find(method, path)) == NEEDS_UPLOAD

    def is_deprecated(self, method: str, path: str) -> bool:
        return bool(self._find(method, path).get("deprecated"))

    def modules(self) -> list[dict]:
        """Every module with its operation counts."""
        desc = {t["name"]: t.get("description", "") for t in self._spec.get("tags", [])}
        versions = self._spec.get("info", {}).get("x-module-versions", {})
        stats: dict[str, dict[str, int]] = {}
        for path, method, op in self._operations():
            s = stats.setdefault(_module_of(path, op), {"operations": 0, "read": 0, "write": 0})
            s["operations"] += 1
            s["read" if method == "get" else "write"] += 1
        return [
            {"module": m, "name": desc.get(m, m), "spec_version": versions.get(m), **s}
            for m, s in sorted(stats.items())
        ]

    def search(self, keyword: str, module: str | None = None, method: str | None = None) -> list[dict]:
        """
        Operations matching every word, best match first (path > operationId/summary > description).
        Deprecated ones come last.
        """
        words = keyword.lower().split()
        scored = []
        for path, verb, op in self._operations():
            if method and verb.upper() != method.upper():
                continue
            mod = _module_of(path, op)
            if module and mod != module.lower():
                continue
            head = f"{path} {op.get('operationId', '')} {op.get('summary', '')}".lower()
            body = op.get("description", "").lower()
            if not all(w in head or w in body for w in words):
                continue
            score = sum(3 if w in path.lower() else 2 if w in head else 1 for w in words)
            scored.append((bool(op.get("deprecated")), -score, path, verb, {
                "method": verb.upper(),
                "path": path,
                "module": mod,
                "summary": op.get("summary", ""),
                "operationId": op.get("operationId", ""),
                **_flags(op),
            }))
        scored.sort(key=lambda t: t[:4])
        return [hit for *_, hit in scored]

    def similar_paths(self, path: str) -> list[str]:
        parts = [p for p in path.lower().split("/") if p and "{" not in p]
        return [p for p in self._paths if parts and all(x in p.lower() for x in parts)]

    def describe(self, method: str, path: str, ref_depth: int) -> dict | None:
        """Parameters, body, responses and caveats of one operation, or None if it isn't in the spec."""
        op = self._paths.get(path, {}).get(method.lower())
        if op is None:
            return None
        depth = max(0, min(ref_depth, 6))

        def inline(node: Any) -> Any:
            return resolve_refs(node, self._spec, 0, depth)

        responses = {}
        for code, r in op.get("responses", {}).items():
            content = r.get("content", {})
            schema = next(iter(content.values()), {}).get("schema") if content else None
            responses[code] = {"description": r.get("description"), "schema": inline(schema) if schema else None}
        body = op.get("requestBody")
        return {
            "method": method.upper(),
            "path": path,
            "module": _module_of(path, op),
            "module_version": op.get("x-module-version"),
            "summary": op.get("summary"),
            **_flags(op),
            "description": (op.get("description") or "")[:3000],
            "parameters": [
                {
                    "name": p.get("name"),
                    "in": p.get("in"),
                    "required": p.get("required", False),
                    "description": (p.get("description") or "")[:300],
                    "schema": inline(p.get("schema", {})),
                    **({"deprecated": True} if p.get("deprecated") else {}),
                }
                for p in op.get("parameters", [])
                if p.get("name") != "Version"
            ],
            "requestBody": inline(body) if body else None,
            "responses": responses,
            "caveats": caveats_for(method, path, op),
        }
