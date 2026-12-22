"""
Secret redaction — CV-CUE returns PSK passphrases, RADIUS secrets, etc. in plain
text. They are masked before reaching the LLM unless the operator sets
CVCUE_REDACT_SECRETS=false.
"""

from __future__ import annotations

import json
import re
from typing import Any

REDACTED = "***REDACTED***"
_SECRET_KEY_PARTS = (
    "passphrase", "password", "secret", "keyvalue", "privatekey", "presharedkey", "wpakey", "grekey",
)
# Matched at the end only: wepKeyType, for one, is a setting and not a secret
_SECRET_KEY_ENDINGS = (
    "wepkey", "sharedkey", "communitystring", "bearertoken", "authtoken", "authorizationkey", "certificatekey",
    "remindmelatertoken",
)
# Matched exactly: pagingSessionId is needed to read the next page. Test and capture sessions have integer
# IDs, which stay visible; only the login session's is a string.
_SECRET_KEYS = ("sessionid",)
_SECRET_HEADER = re.compile(r"auth|token|secret|passw|cookie|api[-_]?key", re.IGNORECASE)


def is_secret_key(key: str) -> bool:
    k = key.lower().replace("_", "")
    return k in _SECRET_KEYS or k.endswith(_SECRET_KEY_ENDINGS) or any(part in k for part in _SECRET_KEY_PARTS)


def _mask(value: Any) -> Any:
    """Mask a secret's non-empty strings; other types under such keys are settings (passwordLength...)."""
    if isinstance(value, str):
        return REDACTED if value else value
    if isinstance(value, list):
        return [_mask(v) for v in value]
    return redact(value)


def _is_secret_header(record: dict) -> bool:
    """Webhook headers and query parameters: {"key": "Authorization", "values": ["Bearer ..."]}."""
    return isinstance(record.get("values"), list) and bool(_SECRET_HEADER.search(str(record.get("key", ""))))


def _mask_all(value: Any) -> Any:
    """Mask every non-empty string at any depth, for a secret whose shape the spec doesn't give."""
    if isinstance(value, dict):
        return {k: _mask_all(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_all(v) for v in value]
    return _mask(value)


def redact(data: Any) -> Any:
    """Recursively replace the string values of secret-looking keys."""
    if isinstance(data, dict):
        secret_header = _is_secret_header(data)
        # Profile overrides: {"key": "SECURITY_PSK_PASSPHRASE", "value": ...}
        secret_override = is_secret_key(str(data.get("key", "")))
        return {
            k: _mask_all(v) if secret_override and k == "value"
            else _mask(v) if is_secret_key(str(k)) or (secret_header and k == "values") else redact(v)
            for k, v in data.items()
        }
    if isinstance(data, list):
        return [redact(v) for v in data]
    return data


def contains_placeholder(body: Any) -> bool:
    """True if a request body would write the placeholder over a real secret."""
    return body is not None and REDACTED in json.dumps(body, default=str)
