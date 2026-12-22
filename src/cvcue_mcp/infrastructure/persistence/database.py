"""
The hosted app's SQLite database: schema, migrations and serialized access.

What is stored
  users          Google account id + email
  connections    a user's CV-CUE API keys. key_value is AES-256-GCM encrypted under a
                 per-record key derived (HKDF-SHA256, random salt) from CVCUE_MASTER_KEY,
                 and is never returned to the browser or to Claude.
  endpoint_notes API quirks Claude saved for the user (cvcue_save_endpoint_note)
  oauth_clients  MCP clients registered through dynamic client registration
  oauth_codes / oauth_tokens
                 authorization codes and access/refresh tokens, stored only as
                 SHA-256 hashes of the token value.
"""

from __future__ import annotations

import secrets
import sqlite3
import threading
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          TEXT PRIMARY KEY,
    google_sub  TEXT UNIQUE NOT NULL,
    email       TEXT NOT NULL,
    name        TEXT,
    created_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS connections (
    id              TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name            TEXT NOT NULL,
    key_id          TEXT NOT NULL,
    key_value_enc   BLOB NOT NULL,
    base_url        TEXT NOT NULL DEFAULT '',
    cid             TEXT NOT NULL DEFAULT '',
    allow_writes    INTEGER NOT NULL DEFAULT 0,
    is_default      INTEGER NOT NULL DEFAULT 0,
    created_at      REAL NOT NULL,
    last_tested_at  REAL,
    last_test_ok    INTEGER,
    last_test_msg   TEXT
);
CREATE INDEX IF NOT EXISTS connections_user ON connections(user_id);
CREATE TABLE IF NOT EXISTS oauth_clients (
    client_id   TEXT PRIMARY KEY,
    info_json   TEXT NOT NULL,
    created_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_requests (
    id          TEXT PRIMARY KEY,
    client_id   TEXT NOT NULL,
    params_json TEXT NOT NULL,
    expires_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_codes (
    code_hash   TEXT PRIMARY KEY,
    data_json   TEXT NOT NULL,
    expires_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS oauth_tokens (
    token_hash  TEXT PRIMARY KEY,
    kind        TEXT NOT NULL,            -- 'access' | 'refresh'
    client_id   TEXT NOT NULL,
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    scopes      TEXT NOT NULL,
    resource    TEXT,
    expires_at  REAL,
    pair_id     TEXT NOT NULL,            -- links an access token to its refresh token
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS oauth_tokens_user ON oauth_tokens(user_id);
CREATE TABLE IF NOT EXISTS endpoint_notes (
    id          TEXT PRIMARY KEY,
    user_id     TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    method      TEXT NOT NULL,
    path        TEXT NOT NULL,
    note        TEXT NOT NULL,
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS endpoint_notes_user ON endpoint_notes(user_id, method, path);
"""

# Columns added after the first release: (table, column, definition)
MIGRATIONS = [
    ("connections", "write_guard", "INTEGER NOT NULL DEFAULT 1"),
]


def new_id(prefix: str = "") -> str:
    return prefix + secrets.token_urlsafe(18)


class Database:
    """One SQLite connection behind one lock, shared by every repository."""

    def __init__(self, path: str | Path) -> None:
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA journal_mode = WAL")
        self._db.executescript(SCHEMA)
        for table, column, definition in MIGRATIONS:
            cols = {r["name"] for r in self._db.execute(f"PRAGMA table_info({table})")}
            if column not in cols:
                self._db.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
        self._lock = threading.Lock()

    def query(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def execute(self, sql: str, args: tuple | dict = ()) -> int:
        """Run one statement; returns the number of rows it changed."""
        with self._lock:
            return self._db.execute(sql, args).rowcount

    def transaction(self, *statements: tuple[str, tuple]) -> None:
        """Run several statements as one unit."""
        with self._lock:
            self._db.execute("BEGIN")
            try:
                for sql, args in statements:
                    self._db.execute(sql, args)
            except BaseException:
                self._db.execute("ROLLBACK")
                raise
            self._db.execute("COMMIT")
