"""Tool settings that the local and the hosted server read from the environment in the same way."""

from __future__ import annotations

import os
from functools import partial
from typing import Any

from ..application.api_explorer import DEFAULT_MAX_RESPONSE_CHARS
from ..config.env import truthy
from ..infrastructure.spec_loader import load_catalog


def common_tool_settings(spec_path: str) -> dict[str, Any]:
    """The ToolDependencies fields that don't depend on the kind of server."""
    return {
        "catalog": partial(load_catalog, spec_path),
        "redact_secrets": truthy(os.environ.get("CVCUE_REDACT_SECRETS"), default=True),
        "max_response_chars": int(os.environ.get("CVCUE_MAX_RESPONSE_CHARS", DEFAULT_MAX_RESPONSE_CHARS)),
    }
