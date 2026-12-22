"""The checks every change to a live network passes through."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ..domain.errors import DomainError, WritesDisabledError
from .ports import GuardProvider


class WriteGate:
    """
    Use in this order: require_enabled(), then require_confirm() and input checks,
    then authorize() with the exact request right before sending it.
    """

    def __init__(self, enabled: Callable[[], bool], guard: GuardProvider) -> None:
        self._enabled = enabled
        self._guard = guard

    @property
    def enabled(self) -> bool:
        return self._enabled()

    def require_enabled(self) -> None:
        if not self.enabled:
            raise WritesDisabledError

    @staticmethod
    def require_confirm(refusal: str, *, confirm: bool) -> None:
        if not confirm:
            raise DomainError(refusal)

    def authorize(self, action: str, request: dict[str, Any], confirm_token: str | None) -> None:
        """Raises ConfirmationRequiredError if write guard is on and this request isn't approved yet."""
        if guard := self._guard():
            guard.check(action, request, confirm_token)
