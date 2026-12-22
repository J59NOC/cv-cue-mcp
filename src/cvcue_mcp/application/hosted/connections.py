"""Manage a signed-in user's saved CV-CUE connections, and their account."""

from __future__ import annotations

import asyncio
import logging
from typing import NamedTuple

from ...domain.errors import DomainError, NotFoundError
from ...domain.tenancy.accounts import Connection, ConnectionRepository, UserRepository
from ...domain.tenancy.credentials import check_base_url
from .ports import GatewayFactory, GatewayPool

log = logging.getLogger(__name__)

_MAX_NAME = 60


class CheckResult(NamedTuple):
    ok: bool
    message: str


class ConnectionService:
    def __init__(self, users: UserRepository, connections: ConnectionRepository, pool: GatewayPool,
                 open_gateway: GatewayFactory, *, allow_writes: bool, allowed_host_suffixes: tuple[str, ...]) -> None:
        self._users = users
        self._connections = connections
        self._pool = pool
        self._open_gateway = open_gateway
        self._allow_writes = allow_writes
        self._allowed_host_suffixes = allowed_host_suffixes

    async def list(self, user_id: str) -> list[Connection]:
        return await asyncio.to_thread(self._connections.list, user_id)

    async def get(self, user_id: str, conn_id: str) -> Connection | None:
        return await asyncio.to_thread(self._connections.get, user_id, conn_id)

    def writes_effective(self, conn: Connection) -> bool:
        """Writes need both the operator's and the user's permission."""
        return conn.allow_writes and self._allow_writes

    async def add(self, user_id: str, *, name: str, key_id: str, key_value: str, base_url: str, cid: str,
                  allow_writes: bool, write_guard: bool) -> CheckResult:
        """Save a connection and try it. It stays saved if the test fails."""
        name = name[:_MAX_NAME].strip()
        if not (name and key_id and key_value):
            raise DomainError("Name, key ID and key value are required.")
        if any(c.name.lower() == name.lower() for c in await self.list(user_id)):
            raise DomainError(f"You already have a connection named '{name}'. Choose another name.")
        if base_url:
            base_url = check_base_url(base_url, self._allowed_host_suffixes, label="Base URL")
        conn = await asyncio.to_thread(self._connections.add, user_id, name=name, key_id=key_id,
                                       key_value=key_value, base_url=base_url, cid=cid,
                                       allow_writes=self._allow_writes and allow_writes)
        if self._allow_writes and not write_guard:
            await self.set_write_guard(conn, on=False)
        return await self.test(conn)

    async def test(self, conn: Connection) -> CheckResult:
        """Sign in to CV-CUE with the stored key and remember how it went."""
        try:
            creds = conn.credentials(await asyncio.to_thread(self._connections.key_value, conn))
            async with self._open_gateway(creds) as gateway:
                s = await gateway.get("/session")
                v = await gateway.get("/system/version")
            role = (s or {}).get("role", "?") if isinstance(s, dict) else "?"
            ver = (v or {}).get("version", "?") if isinstance(v, dict) else "?"
            result = CheckResult(ok=True, message=f"Connected as {role}, CV-CUE {ver}")
        except Exception as exc:
            log.debug("Connection test failed", exc_info=True)
            result = CheckResult(ok=False, message=str(exc)[:200] or type(exc).__name__)
        await asyncio.to_thread(self._connections.record_test, conn.user_id, conn.id,
                                ok=result.ok, msg=result.message)
        return result

    async def make_default(self, conn: Connection) -> None:
        await asyncio.to_thread(self._connections.set_default, conn.user_id, conn.id)

    async def use(self, user_id: str, name: str) -> Connection:
        """Make the connection with this name (case-insensitive) the default."""
        conns = await self.list(user_id)
        wanted = name.strip()
        matches = [c for c in conns if c.name.lower() == wanted.lower()]
        if len(matches) > 1:        # saved before names had to be unique
            matches = [c for c in matches if c.name == wanted] or matches
        if not matches:
            raise NotFoundError(f"No connection named '{name}'. Available: {[c.name for c in conns]}")
        if len(matches) > 1:
            raise DomainError(f"{len(matches)} connections are named '{wanted}' (keys "
                              f"{', '.join(c.key_id_masked for c in matches)}). Choose the default on the dashboard.")
        await self.make_default(matches[0])
        return matches[0]

    async def set_writes(self, conn: Connection, *, allow: bool) -> None:
        await asyncio.to_thread(self._connections.set_writes, conn.user_id, conn.id, allow=allow)
        self._pool.forget_connection(conn.id)

    async def set_write_guard(self, conn: Connection, *, on: bool) -> None:
        await asyncio.to_thread(self._connections.set_write_guard, conn.user_id, conn.id, on=on)

    async def delete(self, conn: Connection) -> None:
        await asyncio.to_thread(self._connections.delete, conn.user_id, conn.id)
        self._pool.forget_connection(conn.id)

    async def delete_account(self, user_id: str) -> None:
        """Remove the user with every stored key and app approval."""
        for conn in await self.list(user_id):
            self._pool.forget_connection(conn.id)
        await asyncio.to_thread(self._users.delete, user_id)
