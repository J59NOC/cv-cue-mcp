"""Tool settings the local and the hosted server share."""

from __future__ import annotations

import os
from dataclasses import dataclass

from .env import BUNDLED_SPEC, truthy

DEFAULT_MAX_RESPONSE_CHARS = 100_000


@dataclass(frozen=True)
class ToolSettings:
    spec_path: str = str(BUNDLED_SPEC)
    redact_secrets: bool = True
    max_response_chars: int = DEFAULT_MAX_RESPONSE_CHARS      # of the API tools

    @classmethod
    def from_env(cls) -> ToolSettings:
        e = os.environ.get
        return cls(
            spec_path=e("CVCUE_OPENAPI_SPEC") or str(BUNDLED_SPEC),
            redact_secrets=truthy(e("CVCUE_REDACT_SECRETS"), default=True),
            max_response_chars=int(e("CVCUE_MAX_RESPONSE_CHARS") or DEFAULT_MAX_RESPONSE_CHARS),
        )
