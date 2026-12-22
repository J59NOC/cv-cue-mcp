"""Errors raised by the domain and the use cases."""

from __future__ import annotations

from typing import Any


class DomainError(Exception):
    """A rule was broken or something wasn't found. The message is shown to the caller verbatim."""

    def __init__(self, message: str, *, status: int = 0, data: Any = None) -> None:
        super().__init__(message)
        self.status = status
        self.data = data


class WritesDisabledError(DomainError):
    """The caller may not change anything through this connection."""

    def __init__(self) -> None:
        super().__init__("Write operations are disabled for this connection.")
