"""Who a tool call is made for: the one thing that differs between the local and the hosted server."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..domain.catalog.notes import NotesRepository
from ..domain.errors import AccountRequiredError, NotConnectedError
from ..domain.safety.write_guard import WriteGuard
from .ports import CvcueGateway


@dataclass(frozen=True)
class Caller:
    """Everything a use case may do on someone's behalf, fixed for the length of one call."""

    session: CvcueGateway | None = None
    problem: str = "No CV-CUE credentials on this request."      # shown when there is no session
    writes: bool = False
    writes_hint: str = ""                      # how this caller can turn writes on
    guard: WriteGuard | None = None            # set when write guard is on
    notes: NotesRepository | None = None       # None: nowhere to keep notes
    user_id: str | None = None                 # hosted, signed-in users only
    connection: str | None = None              # name of the saved connection in use

    @property
    def gateway(self) -> CvcueGateway:
        if self.session is None:
            raise NotConnectedError(self.problem)
        return self.session

    def require_user(self) -> str:
        if self.user_id is None:
            raise AccountRequiredError(
                "Connections are only available when signed in through OAuth (not with a raw API key).")
        return self.user_id

    def require_notes(self) -> NotesRepository:
        if self.notes is None:
            raise AccountRequiredError("Endpoint notes need an account: sign in through OAuth (not a raw API key).")
        return self.notes


# Looked up on every call, because in the hosted app each request has its own caller.
CurrentCaller = Callable[[], Caller]
