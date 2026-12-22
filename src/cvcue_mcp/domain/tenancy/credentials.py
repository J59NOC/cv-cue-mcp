"""CV-CUE credentials and the rules about where they may be sent."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from ..errors import DomainError


class CredentialError(DomainError):
    """The caller's credentials or connection settings are not acceptable."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status      # HTTP status for the web layer


class UnreadableKeyError(DomainError):
    """A stored key can't be decrypted, e.g. because the master key was changed."""

    def __init__(self) -> None:
        super().__init__("The stored key can't be decrypted. Delete this connection and add it again.")


@dataclass(frozen=True)
class CvcueCredentials:
    """
    Either an API key (cloud) or a username and password (on-premises).
    base_url may be empty for API keys: the client then finds the server through Launchpad.
    """

    base_url: str
    key_id: str = ""
    key_value: str = field(default="", repr=False)
    username: str = ""
    password: str = field(default="", repr=False)
    cid: str = ""                 # customer ID, only for multi-customer keys
    verify_ssl: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "base_url", self.base_url.strip().rstrip("/"))

    @property
    def uses_api_key(self) -> bool:
        """A key ID without its value doesn't count: the username and password may be complete."""
        return bool(self.key_id and self.key_value)

    @property
    def auth_type(self) -> str:
        return "apikeycredentials" if self.uses_api_key else "usernamepasswordcredentials"

    @property
    def login_name(self) -> str:
        return self.key_id if self.uses_api_key else self.username

    def is_complete(self) -> bool:
        if self.uses_api_key:
            return True          # base_url may be auto-discovered via Launchpad
        return bool(self.base_url and self.username and self.password)

    def fingerprint(self) -> str:
        """Identifies this key + server + customer without revealing the key."""
        raw = f"{self.key_id}\0{self.key_value}\0{self.base_url}\0{self.cid}"
        return hashlib.sha256(raw.encode()).hexdigest()


_SHORT_KEY_ID = 8     # nothing left to hide by masking


def mask_key_id(key_id: str) -> str:
    return key_id if len(key_id) <= _SHORT_KEY_ID else f"{key_id[:4]}…{key_id[-4:]}"


def check_base_url(url: str, suffixes: tuple[str, ...], label: str = "X-CVCUE-Base-URL") -> str:
    """Only https URLs on an allowed host may receive a caller's key (SSRF guard)."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError as exc:
        raise CredentialError(400, f"{label} is not a valid URL: {exc}") from exc
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host:
        raise CredentialError(400, f"{label} must be an https:// URL")
    if parts.username or parts.password or port not in (None, 443):
        raise CredentialError(400, f"{label} must not contain credentials or a custom port")
    if "?" in url or "#" in url:         # API paths are appended to it
        raise CredentialError(400, f"{label} must not contain a query string or fragment")
    if not any(host == s.lstrip(".") or host.endswith(s if s.startswith(".") else "." + s) for s in suffixes):
        raise CredentialError(
            400, f"{label} host '{host}' is not allowed on this server (allowed: {', '.join(suffixes)})",
        )
    return url.strip().rstrip("/")
