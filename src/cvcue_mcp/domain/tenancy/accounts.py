"""Users of the hosted app and the CV-CUE connections they saved."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from .credentials import CvcueCredentials, mask_key_id


@dataclass
class User:
    id: str
    google_sub: str
    email: str
    name: str | None


@dataclass
class Connection:
    """A saved CV-CUE API key. The key value itself stays in the repository, encrypted."""

    id: str
    user_id: str
    name: str
    key_id: str
    base_url: str
    cid: str
    allow_writes: bool
    write_guard: bool
    is_default: bool
    created_at: float
    last_tested_at: float | None
    last_test_ok: bool | None
    last_test_msg: str | None

    @property
    def key_id_masked(self) -> str:
        return mask_key_id(self.key_id)

    def credentials(self, key_value: str) -> CvcueCredentials:
        return CvcueCredentials(base_url=self.base_url, key_id=self.key_id, key_value=key_value, cid=self.cid)


def default_of(connections: list[Connection]) -> Connection | None:
    """The connection in use: the one marked default, else the first."""
    return next((c for c in connections if c.is_default), connections[0] if connections else None)


class UserRepository(Protocol):
    def upsert(self, google_sub: str, email: str, name: str | None) -> User: ...
    def get(self, user_id: str) -> User | None: ...
    def delete(self, user_id: str) -> None: ...


class ConnectionRepository(Protocol):
    """Every method is scoped to one user, so users can't reach each other's connections."""

    def list(self, user_id: str) -> list[Connection]: ...
    def get(self, user_id: str, conn_id: str) -> Connection | None: ...
    def default(self, user_id: str) -> Connection | None: ...
    def add(self, user_id: str, *, name: str, key_id: str, key_value: str, base_url: str = "", cid: str = "",
            allow_writes: bool = False) -> Connection: ...
    def key_value(self, conn: Connection) -> str: ...
    def set_default(self, user_id: str, conn_id: str) -> bool: ...
    def set_writes(self, user_id: str, conn_id: str, *, allow: bool) -> None: ...
    def set_write_guard(self, user_id: str, conn_id: str, *, on: bool) -> None: ...
    def record_test(self, user_id: str, conn_id: str, *, ok: bool, msg: str) -> None: ...
    def delete(self, user_id: str, conn_id: str) -> None: ...
