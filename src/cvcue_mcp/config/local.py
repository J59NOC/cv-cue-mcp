"""
Credential and server configuration loading for the local server.

Priority order for CV-CUE credentials:
  1. Docker secrets      (/run/secrets/cvcue_*)
  2. Environment vars    (CVCUE_BASE_URL, CVCUE_KEY_ID, ...)
  3. INI file            (~/.cvcue/credentials or CVCUE_CREDENTIALS_FILE, section [cvcue])

Two authentication modes are supported:
  • API key   (cloud):        key_id + key_value          → type "apikeycredentials"
  • Password  (on-premises):  username + password         → type "usernamepasswordcredentials"
"""

from __future__ import annotations

import configparser
import logging
import os
from dataclasses import dataclass, field
from pathlib import Path

from ..domain.tenancy.credentials import CvcueCredentials
from .env import truthy
from .tools import ToolSettings

log = logging.getLogger(__name__)

_SECRETS_DIR = Path("/run/secrets")
_PROJECT_ROOT = Path(__file__).resolve().parents[3]
_DEFAULT_INI = Path.home() / ".cvcue" / "credentials"

_FIELDS = ("base_url", "key_id", "key_value", "username", "password", "cid", "verify_ssl")


@dataclass(frozen=True)
class ServerConfig:
    credentials: CvcueCredentials
    log_level: str = "INFO"
    transport: str = "stdio"        # "stdio" or "http"
    http_host: str = "127.0.0.1"
    http_port: int = 8000
    enable_writes: bool = False     # allow mutating API calls
    write_guard: bool = False       # preview each one first
    notes_path: str = "~/.cvcue-mcp/notes.json"
    tools: ToolSettings = field(default_factory=ToolSettings)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def load_dotenv(paths: list[Path] | None = None) -> None:
    """
    Minimal .env loader (no dependency). Existing environment variables win.
    Looks at CVCUE_ENV_FILE, then ./.env, then the project-root .env.
    """
    candidates = paths or [
        Path(p).expanduser() for p in [os.environ.get("CVCUE_ENV_FILE", "")] if p
    ] + [Path.cwd() / ".env", _PROJECT_ROOT / ".env"]
    for path in candidates:
        if not path.is_file():
            continue
        for raw in path.read_text(encoding="utf-8-sig").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key, val = key.strip().removeprefix("export ").strip(), val.strip()
            for quote in ("'", '"'):
                if val != quote and val.startswith(quote) and val.endswith(quote):
                    val = val[1:-1]
                    break
            os.environ.setdefault(key, val)
        log.debug("Loaded environment from %s", path)
        return


def _build(values: dict[str, str | None], source: str) -> CvcueCredentials | None:
    creds = CvcueCredentials(
        base_url=values.get("base_url") or "",
        key_id=(values.get("key_id") or "").strip(),
        key_value=(values.get("key_value") or "").strip(),
        username=(values.get("username") or "").strip(),
        password=values.get("password") or "",
        cid=(values.get("cid") or "").strip(),
        verify_ssl=truthy(values.get("verify_ssl"), default=True),
    )
    if not creds.is_complete():
        return None
    log.info("Loaded CV-CUE credentials from %s (%s)", source, creds.auth_type)
    return creds


def _read_secret(name: str) -> str | None:
    try:
        return (_SECRETS_DIR / name).read_text(encoding="utf-8").strip() or None
    except FileNotFoundError:
        return None
    except OSError as exc:
        log.warning("Could not read secret %s: %s", name, exc)
        return None


def _load_from_docker_secrets() -> CvcueCredentials | None:
    return _build({f: _read_secret(f"cvcue_{f}") for f in _FIELDS}, "Docker secrets")


def _load_from_env() -> CvcueCredentials | None:
    return _build({f: os.environ.get(f"CVCUE_{f.upper()}") for f in _FIELDS}, "environment")


def _load_from_ini(path: Path | None = None) -> CvcueCredentials | None:
    ini_path = path or Path(os.environ.get("CVCUE_CREDENTIALS_FILE", str(_DEFAULT_INI))).expanduser()
    if not ini_path.exists():
        return None
    parser = configparser.ConfigParser(interpolation=None)
    parser.read(ini_path, encoding="utf-8-sig")
    if "cvcue" not in parser:
        log.warning("INI file %s has no [cvcue] section", ini_path)
        return None
    section = parser["cvcue"]
    return _build({f: section.get(f) for f in _FIELDS}, str(ini_path))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def load_config() -> ServerConfig:
    """Load server configuration. Raises SystemExit(1) if no credentials are found."""
    load_dotenv()
    creds = _load_from_docker_secrets() or _load_from_env() or _load_from_ini()
    if creds is None:
        log.error(
            "No CV-CUE credentials found. Provide CVCUE_KEY_ID + CVCUE_KEY_VALUE (cloud; base URL\n"
            "  is auto-discovered if CVCUE_BASE_URL is unset) or CVCUE_BASE_URL + CVCUE_USERNAME +\n"
            "  CVCUE_PASSWORD (on-prem) via a .env file, environment variables, Docker secrets\n"
            "  (/run/secrets/cvcue_*), or an INI file\n"
            "(~/.cvcue/credentials or CVCUE_CREDENTIALS_FILE, section [cvcue]).",
        )
        raise SystemExit(1)

    return ServerConfig(
        credentials=creds,
        log_level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        transport=os.environ.get("MCP_TRANSPORT", "stdio").lower(),
        http_host=os.environ.get("MCP_HTTP_HOST", "127.0.0.1"),
        http_port=int(os.environ.get("MCP_HTTP_PORT", "8000")),
        enable_writes=truthy(os.environ.get("CVCUE_ENABLE_WRITES"), default=False),
        write_guard=truthy(os.environ.get("CVCUE_WRITE_GUARD"), default=False),
        notes_path=os.environ.get("CVCUE_NOTES_PATH") or ServerConfig.notes_path,
        tools=ToolSettings.from_env(),
    )
