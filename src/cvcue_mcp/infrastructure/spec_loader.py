"""Loads the CV-CUE OpenAPI document."""

from __future__ import annotations

import json
import logging
from pathlib import Path

from ..domain.catalog.api_catalog import ApiCatalog

log = logging.getLogger(__name__)

_cache: dict[str, ApiCatalog] = {}


def load_catalog(spec_path: str) -> ApiCatalog | None:
    """The catalogue for this spec file, read on first use. None (and retried next time) if it can't be read."""
    if spec_path in _cache:
        return _cache[spec_path]
    if not spec_path:
        return None
    try:
        spec = json.loads(Path(spec_path).expanduser().read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("Could not load OpenAPI spec from %s: %s", spec_path, exc)
        return None
    log.info("Loaded OpenAPI spec %s (%d paths)", spec_path, len(spec.get("paths", {})))
    return _cache.setdefault(spec_path, ApiCatalog(spec))
