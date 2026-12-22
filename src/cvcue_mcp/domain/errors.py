"""
Every failure a caller can be told about. `code` is stable and machine-readable, the message is
for people and models, and `details` carries data that helps to fix the call.
"""

from __future__ import annotations

from typing import Any


class DomainError(Exception):
    """A rule was broken. The message is shown to the caller verbatim."""

    code = "invalid_request"

    def __init__(self, message: str, *, details: Any = None) -> None:
        super().__init__(message)
        self.details = details


class NotFoundError(DomainError):
    code = "not_found"


class ResponseTooLargeError(DomainError):
    code = "response_too_large"


class NotConnectedError(DomainError):
    """There is no CV-CUE account behind this call."""

    code = "not_connected"


class AccountRequiredError(DomainError):
    """The feature belongs to a signed-in user, and the caller isn't one."""

    code = "account_required"


class WritesDisabledError(DomainError):
    """The caller may not change anything through this connection."""

    code = "writes_disabled"

    def __init__(self, how_to_enable: str = "") -> None:
        super().__init__(f"Write operations are disabled for this connection. {how_to_enable}".rstrip())


class GatewayError(DomainError):
    """CV-CUE answered a request with an error."""

    code = "upstream_error"

    def __init__(self, message: str, *, status: int | None = None, details: Any = None) -> None:
        super().__init__(message, details=details)
        self.status = status


class GatewayAuthError(GatewayError):
    """CV-CUE or Launchpad rejected the credentials."""

    code = "auth_failed"


class GatewayUnavailableError(GatewayError):
    """CV-CUE is unreachable or failing: says nothing about the credentials or the request."""

    code = "upstream_unavailable"
