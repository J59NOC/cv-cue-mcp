"""Session pool: keeps CV-CUE clients logged in between requests (hosted app)."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field

from ...domain.tenancy.credentials import CvcueCredentials
from .client import CvcueClient

log = logging.getLogger(__name__)


@dataclass
class _Entry:
    client: CvcueClient
    tag: str | None = None
    last_used: float = field(default_factory=time.monotonic)


class ClientPool:
    """Logged-in CV-CUE clients keyed by a hash of the credentials."""

    def __init__(self, max_clients: int = 256, idle_ttl: float = 900.0) -> None:
        self._max = max(1, max_clients)
        self._ttl = idle_ttl
        self._entries: dict[str, _Entry] = {}
        self._lock = asyncio.Lock()

    def __len__(self) -> int:
        return len(self._entries)

    async def get(self, creds: CvcueCredentials, tag: str | None = None) -> CvcueClient:
        key = creds.fingerprint()
        stale: list[CvcueClient] = []
        async with self._lock:
            now = time.monotonic()
            for k, e in list(self._entries.items()):
                if e.client.auth_failed or now - e.last_used > self._ttl:
                    stale.append(self._entries.pop(k).client)
            entry = self._entries.get(key)
            if entry is None:
                while len(self._entries) >= self._max:
                    oldest = min(self._entries, key=lambda k: self._entries[k].last_used)
                    stale.append(self._entries.pop(oldest).client)
                client = CvcueClient(creds)
                await client.__aenter__()
                entry = self._entries[key] = _Entry(client, tag)
            entry.last_used = now
        for c in stale:
            asyncio.create_task(_close_quietly(c))
        return entry.client

    def forget_connection(self, tag: str) -> None:
        for k, e in list(self._entries.items()):
            if e.tag == tag:
                self._entries.pop(k, None)
                asyncio.create_task(_close_quietly(e.client))

    async def close(self) -> None:
        async with self._lock:
            clients = [e.client for e in self._entries.values()]
            self._entries.clear()
        await asyncio.gather(*(_close_quietly(c) for c in clients))


async def _close_quietly(client: CvcueClient) -> None:
    try:
        await client.__aexit__(None, None, None)
    except Exception as exc:  # pragma: no cover - best effort logout
        log.debug("Error closing pooled client: %s", exc)
