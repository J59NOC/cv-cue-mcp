"""Reading environment values."""

from __future__ import annotations

from pathlib import Path

BUNDLED_SPEC = Path(__file__).resolve().parents[1] / "spec" / "cvcue_openapi.json"


def truthy(val: str | None, *, default: bool = False) -> bool:
    if val is None or not str(val).strip():
        return default
    return str(val).strip().lower() in ("1", "true", "yes", "on")
