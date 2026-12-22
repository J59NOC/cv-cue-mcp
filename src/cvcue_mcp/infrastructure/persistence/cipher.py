"""Encryption of stored CV-CUE key values."""

from __future__ import annotations

import base64
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


class Cipher:
    """
    AES-256-GCM. Each value gets its own key, HKDF-SHA256(master key, random 16-byte salt),
    and a random 96-bit nonce. Envelope v2: 0x02 | salt(16) | nonce(12) | ciphertext+tag.
    v1 values (nonce | ciphertext, encrypted directly with the master key) still decrypt,
    and SqliteConnections.upgrade_encryption() rewrites them as v2.
    """

    V2 = 2
    KEY_BYTES = 32
    _INFO = b"cv-cue-mcp connection key v2"

    def __init__(self, master_key_b64: str) -> None:
        key = base64.urlsafe_b64decode(master_key_b64 + "=" * (-len(master_key_b64) % 4))
        if len(key) != self.KEY_BYTES:
            raise ValueError("CVCUE_MASTER_KEY must be 32 bytes, base64url-encoded")
        self._master = key
        self._aes_v1 = AESGCM(key)

    @staticmethod
    def generate_key() -> str:
        return base64.urlsafe_b64encode(os.urandom(32)).decode().rstrip("=")

    def _derive(self, salt: bytes) -> AESGCM:
        return AESGCM(HKDF(algorithm=hashes.SHA256(), length=32, salt=salt, info=self._INFO).derive(self._master))

    def encrypt(self, plaintext: str, aad: str) -> bytes:
        salt, nonce = os.urandom(16), os.urandom(12)
        return bytes([self.V2]) + salt + nonce + self._derive(salt).encrypt(nonce, plaintext.encode(), aad.encode())

    def decrypt_versioned(self, blob: bytes, aad: str) -> tuple[str, int]:
        blob = bytes(blob)
        if blob[:1] == bytes([self.V2]) and len(blob) > 1 + 16 + 12 + 16:
            salt, nonce, ct = blob[1:17], blob[17:29], blob[29:]
            try:
                return self._derive(salt).decrypt(nonce, ct, aad.encode()).decode(), self.V2
            except InvalidTag:
                pass      # a v1 nonce can start with 0x02 too; fall through
        return self._aes_v1.decrypt(blob[:12], blob[12:], aad.encode()).decode(), 1

    def decrypt(self, blob: bytes, aad: str) -> str:
        return self.decrypt_versioned(blob, aad)[0]
