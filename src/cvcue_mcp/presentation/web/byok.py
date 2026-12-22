"""Bring your own key: CV-CUE credentials taken from request headers, no account needed."""

from __future__ import annotations

from starlette.datastructures import Headers

from ...config.env import truthy
from ...config.hosted import HostedSettings
from ...domain.tenancy.credentials import CredentialError, CvcueCredentials, check_base_url


def parse_byok(token: str, headers: Headers, settings: HostedSettings) -> tuple[CvcueCredentials, bool]:
    """Returns (credentials, writes allowed). Write guard is read separately (byok_guard)."""
    key_id, _, key_value = token.partition(":")
    key_id, key_value = key_id.strip(), key_value.strip()
    if not key_id or not key_value:
        raise CredentialError(401, "Bearer key must be '<key_id>:<key_value>'")
    base_url = headers.get("x-cvcue-base-url") or ""
    if base_url:
        base_url = check_base_url(base_url, settings.allowed_host_suffixes)
    creds = CvcueCredentials(base_url=base_url, key_id=key_id, key_value=key_value,
                             cid=(headers.get("x-cvcue-cid") or "").strip(), verify_ssl=True)
    writes = settings.allow_writes and truthy(headers.get("x-cvcue-enable-writes"), default=False)
    return creds, writes


def byok_guard(headers: Headers) -> bool:
    return truthy(headers.get("x-cvcue-write-guard"), default=False)
