"""
SQLite repositories. All methods are synchronous and short; callers run them via
asyncio.to_thread.
"""

from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
import time

from cryptography.exceptions import InvalidTag

from ...domain.tenancy.accounts import Connection, User, default_of
from ...domain.tenancy.credentials import UnreadableKeyError
from .cipher import Cipher
from .database import Database, new_id

log = logging.getLogger(__name__)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class SqliteUsers:
    def __init__(self, db: Database) -> None:
        self._db = db

    def upsert(self, google_sub: str, email: str, name: str | None) -> User:
        rows = self._db.query("SELECT * FROM users WHERE google_sub = ?", (google_sub,))
        if rows:
            self._db.execute("UPDATE users SET email = ?, name = ? WHERE google_sub = ?", (email, name, google_sub))
            uid = rows[0]["id"]
        else:
            uid = new_id("u_")
            self._db.execute("INSERT INTO users VALUES (?, ?, ?, ?, ?)", (uid, google_sub, email, name, time.time()))
        return User(uid, google_sub, email, name)

    def get(self, user_id: str) -> User | None:
        rows = self._db.query("SELECT * FROM users WHERE id = ?", (user_id,))
        return User(rows[0]["id"], rows[0]["google_sub"], rows[0]["email"], rows[0]["name"]) if rows else None

    def delete(self, user_id: str) -> None:
        self._db.execute("DELETE FROM users WHERE id = ?", (user_id,))


class SqliteConnections:
    def __init__(self, db: Database, cipher: Cipher) -> None:
        self._db = db
        self._cipher = cipher

    def upgrade_encryption(self) -> int:
        """
        Re-encrypt any v1 key values with per-record derived keys. Returns how many changed.
        Keys that can't be decrypted are left as they are, so one bad record can't stop the server.
        """
        changed = unreadable = 0
        for r in self._db.query("SELECT id, user_id, key_value_enc FROM connections"):
            aad = f"{r['user_id']}:{r['id']}"
            try:
                plain, version = self._cipher.decrypt_versioned(r["key_value_enc"], aad)
            except InvalidTag:
                unreadable += 1
                continue
            if version != Cipher.V2:
                self._db.execute("UPDATE connections SET key_value_enc = ? WHERE id = ?",
                                 (self._cipher.encrypt(plain, aad), r["id"]))
                changed += 1
        if unreadable:
            log.error("%d stored key(s) can't be decrypted: was CVCUE_MASTER_KEY changed?", unreadable)
        return changed

    @staticmethod
    def _conn(r: sqlite3.Row) -> Connection:
        return Connection(
            id=r["id"], user_id=r["user_id"], name=r["name"], key_id=r["key_id"], base_url=r["base_url"],
            cid=r["cid"], allow_writes=bool(r["allow_writes"]), write_guard=bool(r["write_guard"]),
            is_default=bool(r["is_default"]),
            created_at=r["created_at"], last_tested_at=r["last_tested_at"],
            last_test_ok=None if r["last_test_ok"] is None else bool(r["last_test_ok"]),
            last_test_msg=r["last_test_msg"],
        )

    def list(self, user_id: str) -> list[Connection]:
        rows = self._db.query(
            "SELECT * FROM connections WHERE user_id = ? ORDER BY is_default DESC, created_at", (user_id,),
        )
        return [self._conn(r) for r in rows]

    def get(self, user_id: str, conn_id: str) -> Connection | None:
        rows = self._db.query("SELECT * FROM connections WHERE user_id = ? AND id = ?", (user_id, conn_id))
        return self._conn(rows[0]) if rows else None

    def default(self, user_id: str) -> Connection | None:
        return default_of(self.list(user_id))

    def add(
        self, user_id: str, *, name: str, key_id: str, key_value: str,
        base_url: str = "", cid: str = "", allow_writes: bool = False,
    ) -> Connection:
        cid_ = new_id("c_")
        first = not self._db.query("SELECT 1 FROM connections WHERE user_id = ?", (user_id,))
        enc = self._cipher.encrypt(key_value, aad=f"{user_id}:{cid_}")
        self._db.execute(
            "INSERT INTO connections (id, user_id, name, key_id, key_value_enc, base_url, cid, allow_writes,"
            " is_default, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (cid_, user_id, name, key_id, enc, base_url, cid, int(allow_writes), int(first), time.time()),
        )
        conn = self.get(user_id, cid_)
        if conn is None:
            raise RuntimeError("The saved connection could not be read back")
        return conn

    def key_value(self, conn: Connection) -> str:
        rows = self._db.query("SELECT key_value_enc FROM connections WHERE id = ? AND user_id = ?",
                              (conn.id, conn.user_id))
        try:
            return self._cipher.decrypt(rows[0]["key_value_enc"], aad=f"{conn.user_id}:{conn.id}")
        except InvalidTag as exc:
            raise UnreadableKeyError from exc

    def set_default(self, user_id: str, conn_id: str) -> bool:
        if not self.get(user_id, conn_id):
            return False
        self._db.transaction(
            ("UPDATE connections SET is_default = 0 WHERE user_id = ?", (user_id,)),
            ("UPDATE connections SET is_default = 1 WHERE user_id = ? AND id = ?", (user_id, conn_id)),
        )
        return True

    def set_writes(self, user_id: str, conn_id: str, *, allow: bool) -> None:
        self._db.execute("UPDATE connections SET allow_writes = ? WHERE user_id = ? AND id = ?",
                         (int(allow), user_id, conn_id))

    def set_write_guard(self, user_id: str, conn_id: str, *, on: bool) -> None:
        self._db.execute("UPDATE connections SET write_guard = ? WHERE user_id = ? AND id = ?",
                         (int(on), user_id, conn_id))

    def record_test(self, user_id: str, conn_id: str, *, ok: bool, msg: str) -> None:
        self._db.execute(
            "UPDATE connections SET last_tested_at = ?, last_test_ok = ?, last_test_msg = ?"
            " WHERE user_id = ? AND id = ?",
            (time.time(), int(ok), msg[:300], user_id, conn_id),
        )

    def delete(self, user_id: str, conn_id: str) -> None:
        was_default = (c := self.get(user_id, conn_id)) is not None and c.is_default
        self._db.execute("DELETE FROM connections WHERE user_id = ? AND id = ?", (user_id, conn_id))
        if was_default and (rest := self.list(user_id)):
            self.set_default(user_id, rest[0].id)


class SqliteNotes:
    """Endpoint notes of one signed-in user."""

    def __init__(self, db: Database, user_id: str) -> None:
        self._db = db
        self._user_id = user_id

    def list(self, method: str, path: str) -> list[dict]:
        rows = self._db.query("SELECT * FROM endpoint_notes WHERE user_id = ? AND method = ? AND path = ?"
                              " ORDER BY created_at",
                              (self._user_id, method, path))
        return [dict(r) for r in rows]

    def count(self, method: str | None = None, path: str | None = None) -> int:
        if method is None:
            return self._db.query("SELECT COUNT(*) AS n FROM endpoint_notes WHERE user_id = ?",
                                  (self._user_id,))[0]["n"]
        return self._db.query("SELECT COUNT(*) AS n FROM endpoint_notes WHERE user_id = ? AND method = ? AND path = ?",
                              (self._user_id, method, path))[0]["n"]

    def add(self, method: str, path: str, note: str) -> dict:
        rec = {"id": new_id("n_"), "user_id": self._user_id, "method": method, "path": path, "note": note,
               "created_at": time.time()}
        self._db.execute("INSERT INTO endpoint_notes VALUES (:id, :user_id, :method, :path, :note, :created_at)", rec)
        return rec

    def delete(self, note_id: str) -> bool:
        return self._db.execute("DELETE FROM endpoint_notes WHERE user_id = ? AND id = ?", (self._user_id, note_id)) > 0


class SqliteOAuth:
    """OAuth clients, pending requests, codes and tokens."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def save_client(self, client_id: str, info: dict) -> None:
        self._db.execute("INSERT OR REPLACE INTO oauth_clients VALUES (?, ?, ?)",
                         (client_id, json.dumps(info), time.time()))

    def get_client(self, client_id: str) -> dict | None:
        rows = self._db.query("SELECT info_json FROM oauth_clients WHERE client_id = ?", (client_id,))
        return json.loads(rows[0]["info_json"]) if rows else None

    def save_request(self, client_id: str, params: dict, ttl: float = 900) -> str:
        rid = new_id("r_")
        self._db.execute("INSERT INTO oauth_requests VALUES (?, ?, ?, ?)",
                         (rid, client_id, json.dumps(params), time.time() + ttl))
        return rid

    def get_request(self, rid: str) -> tuple[str, dict] | None:
        rows = self._db.query("SELECT * FROM oauth_requests WHERE id = ? AND expires_at > ?", (rid, time.time()))
        return (rows[0]["client_id"], json.loads(rows[0]["params_json"])) if rows else None

    def delete_request(self, rid: str) -> None:
        self._db.execute("DELETE FROM oauth_requests WHERE id = ?", (rid,))

    def save_code(self, code: str, data: dict) -> None:
        self._db.execute("INSERT INTO oauth_codes VALUES (?, ?, ?)",
                         (token_hash(code), json.dumps(data), data["expires_at"]))

    def get_code(self, code: str) -> dict | None:
        rows = self._db.query("SELECT data_json FROM oauth_codes WHERE code_hash = ? AND expires_at > ?",
                              (token_hash(code), time.time()))
        return json.loads(rows[0]["data_json"]) if rows else None

    def delete_code(self, code: str) -> bool:
        return self._db.execute("DELETE FROM oauth_codes WHERE code_hash = ?", (token_hash(code),)) > 0

    def save_token(self, token: str, kind: str, *, client_id: str, user_id: str, scopes: list[str],
                   resource: str | None, expires_at: float | None, pair_id: str) -> None:
        self._db.execute(
            "INSERT INTO oauth_tokens VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (token_hash(token), kind, client_id, user_id, " ".join(scopes), resource, expires_at, pair_id, time.time()),
        )

    def get_token(self, token: str, kind: str) -> sqlite3.Row | None:
        rows = self._db.query(
            "SELECT * FROM oauth_tokens WHERE token_hash = ? AND kind = ? AND (expires_at IS NULL OR expires_at > ?)",
            (token_hash(token), kind, time.time()),
        )
        return rows[0] if rows else None

    def revoke_pair(self, pair_id: str) -> bool:
        return self._db.execute("DELETE FROM oauth_tokens WHERE pair_id = ?", (pair_id,)) > 0

    def revoke_user_tokens(self, user_id: str) -> int:
        return self._db.execute("DELETE FROM oauth_tokens WHERE user_id = ?", (user_id,))

    def active_grants(self, user_id: str) -> list[dict]:
        rows = self._db.query(
            "SELECT t.client_id, MIN(t.created_at) AS since, c.info_json FROM oauth_tokens t "
            "LEFT JOIN oauth_clients c ON c.client_id = t.client_id "
            "WHERE t.user_id = ? AND t.kind = 'refresh' AND (t.expires_at IS NULL OR t.expires_at > ?) "
            "GROUP BY t.client_id",
            (user_id, time.time()),
        )
        out = []
        for r in rows:
            info = json.loads(r["info_json"]) if r["info_json"] else {}
            out.append({"client_id": r["client_id"], "client_name": info.get("client_name") or "MCP client",
                        "since": r["since"]})
        return out

    def revoke_client_for_user(self, user_id: str, client_id: str) -> None:
        self._db.execute("DELETE FROM oauth_tokens WHERE user_id = ? AND client_id = ?", (user_id, client_id))

    def purge_expired(self) -> None:
        now = time.time()
        self._db.execute("DELETE FROM oauth_requests WHERE expires_at <= ?", (now,))
        self._db.execute("DELETE FROM oauth_codes WHERE expires_at <= ?", (now,))
        self._db.execute("DELETE FROM oauth_tokens WHERE expires_at IS NOT NULL AND expires_at <= ?", (now,))
