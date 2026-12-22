"""Who is making the current request, and which CV-CUE account it goes to."""

from __future__ import annotations

import asyncio
from contextvars import ContextVar
from dataclasses import dataclass

from ...domain.safety.write_guard import WriteGuard
from ...domain.tenancy.accounts import ConnectionRepository
from ...domain.tenancy.credentials import CvcueCredentials, UnreadableKeyError, mask_key_id
from ..ports import CvcueGateway, GatewayPool


@dataclass(frozen=True)
class Caller:
    gateway: CvcueGateway | None
    writes: bool = False
    guard: WriteGuard | None = None    # set when write guard is on for this caller
    user_id: str | None = None         # None for raw API keys
    connection: str | None = None      # name of the connection in use
    problem: str | None = None         # why there is no gateway


_current: ContextVar[Caller | None] = ContextVar("cvcue_caller", default=None)
set_current_caller = _current.set
reset_current_caller = _current.reset


def current_caller() -> Caller | None:
    return _current.get()


def current_gateway() -> CvcueGateway:
    caller = current_caller()
    if caller is None:
        raise RuntimeError("No CV-CUE credentials on this request")
    if caller.gateway is None:
        raise RuntimeError(caller.problem or "No CV-CUE connection")
    return caller.gateway


def current_writes() -> bool:
    caller = current_caller()
    return bool(caller and caller.writes)


def current_guard() -> WriteGuard | None:
    caller = current_caller()
    return caller.guard if caller else None


class CallerResolver:
    """Turns an authenticated identity into a Caller. allow_writes is the operator's ceiling."""

    def __init__(self, connections: ConnectionRepository, pool: GatewayPool, guard_secret: bytes,
                 *, allow_writes: bool, dashboard_url: str) -> None:
        self._connections = connections
        self._pool = pool
        self._guard_secret = guard_secret
        self._allow_writes = allow_writes
        self._dashboard_url = dashboard_url

    async def for_raw_key(self, creds: CvcueCredentials, *, writes: bool, guarded: bool) -> Caller:
        guard = WriteGuard(self._guard_secret, f"byok:{creds.fingerprint()}",
                           f"raw API key {mask_key_id(creds.key_id)}") if guarded else None
        return Caller(await self._pool.get(creds), writes=self._allow_writes and writes, guard=guard)

    def release(self, caller: Caller) -> None:
        """The request is done with its gateway."""
        if caller.gateway is not None:
            self._pool.release(caller.gateway)

    async def for_user(self, user_id: str) -> Caller:
        conn = await asyncio.to_thread(self._connections.default, user_id)
        if conn is None:
            return Caller(None, user_id=user_id,
                          problem=f"No CV-CUE connection saved. Add one at {self._dashboard_url}")
        try:
            creds = conn.credentials(await asyncio.to_thread(self._connections.key_value, conn))
        except UnreadableKeyError as exc:
            return Caller(None, user_id=user_id, connection=conn.name,
                          problem=f"Connection '{conn.name}': {exc} Manage it at {self._dashboard_url}")
        guard = WriteGuard(self._guard_secret, f"{user_id}:{conn.id}",
                           f"connection '{conn.name}' ({conn.key_id_masked})") if conn.write_guard else None
        return Caller(await self._pool.get(creds, tag=conn.id), writes=self._allow_writes and conn.allow_writes,
                      guard=guard, user_id=user_id, connection=conn.name)
