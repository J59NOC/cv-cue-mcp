"""
Write guard — confirm before write. When on, a write is not sent the first time:
the caller gets a preview plus a confirm token, and only an identical repeat of
the call carrying that token executes. The token is an HMAC over the caller,
the connection and a canonical fingerprint of the exact request, and expires
after GUARD_TTL seconds. It is a change-control safety net, not an
authorization boundary (that is the CV-CUE key's role).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from dataclasses import dataclass, field
from typing import Any

GUARD_TTL = 600


@dataclass(frozen=True)
class WriteRequest:
    """One change to the network: what the user approves is exactly what is sent."""

    action: str       # what it does, e.g. "reboot_aps"
    method: str
    path: str
    body: Any = None
    query: dict[str, Any] | None = None
    version: str | None = None

    def preview(self) -> dict[str, Any]:
        """The request as shown to the user; unused parts are left out."""
        optional = {"query": self.query or None, "body": self.body, "version": self.version or None}
        return {"method": self.method, "path": self.path, **{k: v for k, v in optional.items() if v is not None}}


@dataclass(frozen=True)
class WritePreview:
    action: str
    target: str
    request: dict[str, Any]
    confirm_token: str
    expires_in_seconds: int = GUARD_TTL


class ConfirmationRequiredError(Exception):
    """Nothing was sent: the user has to approve this preview first."""

    def __init__(self, preview: WritePreview, *, token_rejected: bool) -> None:
        super().__init__(f"{preview.action} needs confirmation")
        self.preview = preview
        self.token_rejected = token_rejected     # a token was given but is expired or for another request


@dataclass(frozen=True)
class WriteGuard:
    secret: bytes = field(repr=False)
    subject: str      # binds tokens to one caller + connection
    target: str       # shown in the preview, e.g. "connection 'HQ' (KEY-…1234)"

    def check(self, request: WriteRequest, confirm_token: str | None) -> None:
        """Return if the write may go ahead; otherwise raise ConfirmationRequiredError."""
        shown = request.preview()
        fp = self._fingerprint(request.action, shown)
        now = int(time.time())
        if confirm_token:
            exp, _, mac = confirm_token.partition(".")
            if exp.isdigit() and int(exp) >= now and hmac.compare_digest(mac, self._sign(exp, fp)):
                return
        exp = str(now + GUARD_TTL)
        preview = WritePreview(request.action, self.target, shown, f"{exp}.{self._sign(exp, fp)}")
        raise ConfirmationRequiredError(preview, token_rejected=bool(confirm_token))

    def _fingerprint(self, action: str, request: Any) -> str:
        canon = json.dumps({"a": action, "r": request}, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(f"{self.subject}\0{canon}".encode()).hexdigest()

    def _sign(self, exp: str, fp: str) -> str:
        return hmac.new(self.secret, f"{exp}.{fp}".encode(), hashlib.sha256).hexdigest()[:40]
