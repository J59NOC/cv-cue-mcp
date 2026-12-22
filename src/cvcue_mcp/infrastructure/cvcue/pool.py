"""Session pool: keeps CV-CUE clients logged in between requests (hosted app)."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from ...domain.tenancy.credentials import CvcueCredentials
from .client import CvcueClient

log = logging.getLogger(__name__)


@dataclass
class _Entry:
    client: CvcueClient
    tag: str | None = None
    last_used: float = field(default_factory=time.monotonic)
    leases: int = 0          # requests using the client right now
    retired: bool = False    # no longer handed out; closed when the last lease ends


class ClientPool:
    """
    Logged-in CV-CUE clients keyed by a hash of the credentials. Every get() needs a release():
    a client dropped from the pool stays open until the requests using it are done.
    """

    def __init__(self, max_clients: int = 256, idle_ttl: float = 900.0,
                 new_client: Callable[[CvcueCredentials], CvcueClient] = CvcueClient) -> None:
        self._max = max(1, max_clients)
        self._ttl = idle_ttl
        self._new_client = new_client
        self._entries: dict[str, _Entry] = {}
        self._leased: dict[CvcueClient, _Entry] = {}
        self._lock = asyncio.Lock()
        self._closing: set[asyncio.Task[None]] = set()     # keeps running tasks from being collected

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def in_use(self) -> int:
        """Clients that requests are using right now."""
        return len(self._leased)

    async def get(self, creds: CvcueCredentials, tag: str | None = None) -> CvcueClient:
        key = creds.fingerprint()
        async with self._lock:
            now = time.monotonic()
            for k, e in list(self._entries.items()):
                if e.client.auth_failed or (not e.leases and now - e.last_used > self._ttl):
                    self._retire(k)
            entry = self._entries.get(key)
            if entry is None:
                while len(self._entries) >= self._max:
                    self._retire(min(self._entries, key=self._eviction_order))
                client = self._new_client(creds)
                await client.__aenter__()
                entry = self._entries[key] = _Entry(client, tag)
            entry.last_used = now
            entry.leases += 1
            self._leased[entry.client] = entry
        return entry.client

    def release(self, client: CvcueClient) -> None:
        entry = self._leased.get(client)
        if entry is None:
            return
        entry.leases -= 1
        entry.last_used = time.monotonic()
        if entry.leases == 0:
            del self._leased[client]
            if entry.retired:
                self._close_soon(client)

    def _eviction_order(self, key: str) -> tuple[bool, float]:
        """Clients that never signed in go first, so made-up keys can't push out working sessions."""
        entry = self._entries[key]
        return entry.client.logged_in, entry.last_used

    def _retire(self, key: str) -> None:
        entry = self._entries.pop(key)
        entry.retired = True
        if not entry.leases:
            self._close_soon(entry.client)

    def forget_connection(self, tag: str) -> None:
        for k, e in list(self._entries.items()):
            if e.tag == tag:
                self._retire(k)

    def _close_soon(self, client: CvcueClient) -> None:
        task = asyncio.create_task(_close_quietly(client))
        self._closing.add(task)
        task.add_done_callback(self._closing.discard)

    async def close(self) -> None:
        async with self._lock:
            clients = {e.client for e in self._entries.values()} | set(self._leased)
            self._entries.clear()
            self._leased.clear()
        await asyncio.gather(*self._closing, *(_close_quietly(c) for c in clients))


async def _close_quietly(client: CvcueClient) -> None:
    try:
        await client.__aexit__(None, None, None)
    except Exception:  # pragma: no cover - best effort logout
        log.debug("Error closing pooled client", exc_info=True)
