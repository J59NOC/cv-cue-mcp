"""Operator settings for the hosted app (see bootstrap/hosted.py for the list of variables)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .env import truthy
from .tools import ToolSettings


@dataclass(frozen=True)
class HostedSettings:
    public_url: str = "http://localhost:8080"
    master_key: str = ""
    session_secret: str = ""
    db_path: str = "/data/cvcue.db"
    google_client_id: str = ""
    google_client_secret: str = ""
    dev_login: bool = False
    allow_writes: bool = False
    allowed_host_suffixes: tuple[str, ...] = (".wifi.arista.com",)
    pool_max: int = 256
    pool_idle_ttl: float = 900.0
    registrations_per_minute: int = 5      # OAuth client registrations, per IP
    http_host: str = "0.0.0.0"  # noqa: S104 - a public server in a container
    http_port: int = 8080
    tools: ToolSettings = field(default_factory=ToolSettings)

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @classmethod
    def from_env(cls) -> HostedSettings:
        e = os.environ.get
        suffixes = e("CVCUE_ALLOWED_HOST_SUFFIXES", ".wifi.arista.com")
        s = cls(
            public_url=(e("CVCUE_PUBLIC_URL") or "").rstrip("/"),
            master_key=e("CVCUE_MASTER_KEY", ""),
            session_secret=e("CVCUE_SESSION_SECRET", ""),
            db_path=e("CVCUE_DB_PATH", "/data/cvcue.db"),
            google_client_id=e("GOOGLE_CLIENT_ID", ""),
            google_client_secret=e("GOOGLE_CLIENT_SECRET", ""),
            dev_login=truthy(e("CVCUE_DEV_LOGIN"), default=False),
            allow_writes=truthy(e("CVCUE_ENABLE_WRITES"), default=False),
            allowed_host_suffixes=tuple(x.strip().lower() for x in suffixes.split(",") if x.strip()),
            pool_max=int(e("CVCUE_POOL_MAX", "256")),
            pool_idle_ttl=float(e("CVCUE_POOL_IDLE_TTL", "900")),
            registrations_per_minute=int(e("CVCUE_REGISTER_PER_MINUTE", "5")),
            http_host=e("MCP_HTTP_HOST", cls.http_host),
            http_port=int(e("PORT") or e("MCP_HTTP_PORT") or cls.http_port),
            tools=ToolSettings.from_env(),
        )
        missing = [n for n, v in (("CVCUE_PUBLIC_URL", s.public_url), ("CVCUE_MASTER_KEY", s.master_key),
                                  ("CVCUE_SESSION_SECRET", s.session_secret)) if not v]
        if missing:
            raise SystemExit(f"Hosted mode needs: {', '.join(missing)}. Generate keys with: "
                             "python -c 'import secrets;print(secrets.token_urlsafe(32))'")
        if s.dev_login and (urlsplit(s.public_url).hostname or "") not in ("localhost", "127.0.0.1"):
            raise SystemExit("CVCUE_DEV_LOGIN is only allowed when CVCUE_PUBLIC_URL is localhost")
        return s
