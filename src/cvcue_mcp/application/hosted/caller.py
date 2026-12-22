"""Works out the Caller behind each request to the hosted app."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextvars import ContextVar

from ...domain.catalog.notes import NotesRepository
from ...domain.safety.write_guard import WriteGuard
from ...domain.tenancy.accounts import ConnectionRepository
from ...domain.tenancy.credentials import CvcueCredentials, UnreadableKeyError, mask_key_id
from ..caller import Caller
from .ports import GatewayPool

_NOBODY = Caller()
_current: ContextVar[Caller] = ContextVar("cvcue_caller", default=_NOBODY)
set_current_caller = _current.set
reset_current_caller = _current.reset
current_caller = _current.get

_OPERATOR_FORBIDS = "The operator of this server doesn't allow them."


class CallerResolver:
    """Turns an authenticated identity into a Caller. allow_writes is the operator's ceiling."""

    def __init__(self, connections: ConnectionRepository, pool: GatewayPool, guard_secret: bytes,
                 notes_of: Callable[[str], NotesRepository], *, allow_writes: bool, dashboard_url: str) -> None:
        self._connections = connections
        self._pool = pool
        self._guard_secret = guard_secret
        self._notes_of = notes_of
        self._allow_writes = allow_writes
        self._dashboard_url = dashboard_url

    async def for_raw_key(self, creds: CvcueCredentials, *, writes: bool, guarded: bool) -> Caller:
        guard = WriteGuard(self._guard_secret, f"byok:{creds.fingerprint()}",
                           f"raw API key {mask_key_id(creds.key_id)}") if guarded else None
        return Caller(await self._pool.get(creds), writes=self._allow_writes and writes, guard=guard,
                      writes_hint=self._hint("Send the header 'X-CVCUE-Enable-Writes: true' to turn them on."))

    async def for_user(self, user_id: str) -> Caller:
        notes = self._notes_of(user_id)
        conn = await asyncio.to_thread(self._connections.default, user_id)
        if conn is None:
            return Caller(problem=f"No CV-CUE connection saved. Add one at {self._dashboard_url}",
                          user_id=user_id, notes=notes)
        try:
            creds = conn.credentials(await asyncio.to_thread(self._connections.key_value, conn))
        except UnreadableKeyError as exc:
            return Caller(problem=f"Connection '{conn.name}': {exc} Manage it at {self._dashboard_url}",
                          user_id=user_id, connection=conn.name, notes=notes)
        guard = WriteGuard(self._guard_secret, f"{user_id}:{conn.id}",
                           f"connection '{conn.name}' ({conn.key_id_masked})") if conn.write_guard else None
        return Caller(await self._pool.get(creds, tag=conn.id), writes=self._allow_writes and conn.allow_writes,
                      writes_hint=self._hint(f"The user can turn them on for '{conn.name}' at {self._dashboard_url}"),
                      guard=guard, notes=notes, user_id=user_id, connection=conn.name)

    def _hint(self, how: str) -> str:
        return how if self._allow_writes else _OPERATOR_FORBIDS

    def release(self, caller: Caller) -> None:
        """The request is done with its gateway."""
        if caller.session is not None:
            self._pool.release(caller.session)
