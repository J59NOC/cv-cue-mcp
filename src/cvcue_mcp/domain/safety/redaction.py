"""
Secret redaction — CV-CUE returns PSK passphrases, RADIUS secrets, etc. in plain
text. They are masked before reaching the LLM unless the operator sets
CVCUE_REDACT_SECRETS=false.
"""

from __future__ import annotations

import json
from typing import Any

REDACTED = "***REDACTED***"
_SECRET_KEY_PARTS = (
    "passphrase", "password", "secret", "keyvalue", "privatekey", "presharedkey", "wpakey", "grekey",
)


def is_secret_key(key: str) -> bool:
    k = key.lower().replace("_", "")
    return any(part in k for part in _SECRET_KEY_PARTS)


def redact(data: Any) -> Any:
    """Recursively replace non-empty string values of secret-looking keys."""
    if isinstance(data, dict):
        return {
            k: REDACTED if isinstance(v, str) and v and is_secret_key(str(k)) else redact(v)
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [redact(v) for v in data]
    return data


def contains_placeholder(body: Any) -> bool:
    """True if a request body would write the placeholder over a real secret."""
    return body is not None and REDACTED in json.dumps(body, default=str)
