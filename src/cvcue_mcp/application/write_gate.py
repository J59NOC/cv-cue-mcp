"""The only way to change a live network."""

from __future__ import annotations

from typing import Any

from ..domain.errors import DomainError, WritesDisabledError
from ..domain.safety.write_guard import WriteRequest
from .caller import CurrentCaller


class WriteGate:
    """
    send() makes every check itself, so a write can't skip one. Services call require_enabled() and
    require_confirm() first only to give the most useful refusal before looking at the input.
    """

    def __init__(self, caller: CurrentCaller) -> None:
        self._caller = caller

    @property
    def enabled(self) -> bool:
        return self._caller().writes

    def require_enabled(self) -> None:
        caller = self._caller()
        _ = caller.gateway          # "not connected" explains more than "writes disabled"
        if not caller.writes:
            raise WritesDisabledError(caller.writes_hint)

    @staticmethod
    def require_confirm(refusal: str, *, confirm: bool) -> None:
        if not confirm:
            raise DomainError(refusal)

    async def send(self, request: WriteRequest, confirm_token: str | None) -> Any:
        """
        Send the request and return CV-CUE's answer. Raises ConfirmationRequiredError, with nothing
        sent, if write guard is on and this exact request isn't approved yet.
        """
        self.require_enabled()
        caller = self._caller()
        if caller.guard:
            caller.guard.check(request, confirm_token)
        return await caller.gateway.request(request.method, request.path, params=request.query, json=request.body,
                                            version=request.version)
