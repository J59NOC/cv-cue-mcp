"""
Arista CV-CUE API client with session-cookie authentication.

CV-CUE is session based: POST /session with credentials returns a JSESSIONID
cookie that must accompany every later request. This client:
  - Logs in lazily on first use (so the MCP server starts even if CV-CUE is unreachable)
  - Keeps the session cookie in the httpx cookie jar
  - Re-authenticates once on HTTP 401 (session expired / idle timeout)
  - Retries 429 / 5xx / network errors with backoff
  - Follows redirects for GET only: a redirected POST can turn into a GET that changes nothing
  - Sends the optional `Version` header (module API version) when asked
  - Adds the CID query parameter for multi-customer API keys
  - Discovers the CV-CUE server URL from Launchpad when CVCUE_BASE_URL is unset (API keys)
  - Logs out (DELETE /session) on shutdown
"""

from __future__ import annotations

import asyncio
import logging
from http import HTTPStatus
from typing import Any, Self
from urllib.parse import parse_qs, urlsplit

import httpx

from ...domain.errors import GatewayAuthError, GatewayError, GatewayUnavailableError
from ...domain.tenancy.credentials import CvcueCredentials

log = logging.getLogger(__name__)

LAUNCHPAD_URL = "https://launchpad.wifi.arista.com/api/v2"
_REQUEST_TIMEOUT = 60.0
_MAX_RETRIES = 3
_REJECTED = (HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN)
_BAD_LOGIN = (*_REJECTED, HTTPStatus.BAD_REQUEST, HTTPStatus.UNPROCESSABLE_ENTITY)
# Arista's Launchpad examples use camelCase, but its CV-CUE ones lower case: try the second if the first is refused
_LAUNCHPAD_TYPES = ("apiKeyCredentials", "apikeycredentials")
_WIRELESS_MANAGER = 2     # Launchpad service_type_id of CV-CUE (3 = Guest Manager)
_RETRY_BACKOFF = [1.0, 2.0, 4.0]
_BINARY_TYPES = ("application/zip", "application/octet-stream", "application/pdf", "image/")
_SESSION_TIMEOUT = 3600   # idle timeout requested at login (seconds)
_MAX_ERROR_BODY = 4000    # characters of an error response passed on
_MAYBE_DONE = " It may still have been carried out: check before trying again."


def session_body(creds: CvcueCredentials, timeout: int = _SESSION_TIMEOUT) -> dict[str, Any]:
    """Request body for POST /session."""
    if creds.uses_api_key:
        return {
            "type": creds.auth_type,
            "keyId": creds.key_id,
            "keyValue": creds.key_value,
            "clientIdentifier": "cv-cue-mcp",
            "timeout": timeout,
        }
    return {
        "type": creds.auth_type,
        "username": creds.username,
        "password": creds.password,
        "timeout": timeout,
    }


def _pick_service(entries: list[dict], cid: str) -> tuple[str, str]:
    """
    (server URL, customer ID) of the Wireless Manager service to use: the customer's own if cid is set,
    else the first. For multi-customer keys, service_url can carry the customer as "?CID=...". One that
    names no customer can serve any; one that names another customer is never used.
    """
    found = []
    for entry in entries:
        service = entry.get("service") or {}
        if service.get("service_type_id") == _WIRELESS_MANAGER and service.get("service_url"):
            parts = urlsplit(service["service_url"].replace("\\/", "/"))
            url_cid = parse_qs(parts.query).get("CID", [""])[0]
            found.append((f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}", url_cid))
    if not found:
        raise GatewayAuthError(
            "Launchpad lists no CV-CUE Wireless Manager service for this key; set CVCUE_BASE_URL.",
        )
    if not cid:
        return found[0]
    match = next((s for s in found if s[1] == cid), None) or next((s for s in found if not s[1]), None)
    if match is None:
        raise GatewayAuthError(
            f"Launchpad lists no CV-CUE service for customer {cid}, only for {', '.join(s[1] for s in found)}. "
            "Check the customer ID.",
        )
    return match


class CvcueClient:
    """Async CV-CUE API client."""

    def __init__(self, creds: CvcueCredentials, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._creds = creds
        self._base_url = creds.base_url      # both may be filled in by Launchpad
        self._cid = creds.cid
        self._transport = transport
        self._http: httpx.AsyncClient | None = None
        self._lock = asyncio.Lock()
        self._logged_in = False
        self._session_gen = 0          # bumps on every successful login
        self.session_info: Any = None
        self._url_discovered = False
        self._url_suspect = False    # look the discovered URL up again: the server may have moved
        self.auth_failed = False      # set when CV-CUE/Launchpad rejects the credentials

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def logged_in(self) -> bool:
        return self._logged_in

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def __aenter__(self) -> Self:
        self._http = httpx.AsyncClient(
            timeout=_REQUEST_TIMEOUT,
            verify=self._creds.verify_ssl,
            # Some endpoints only offer CSV or plain text, so accept those too when there is no JSON
            headers={"Accept": "application/json, */*;q=0.5", "User-Agent": "cv-cue-mcp"},
            transport=self._transport,
        )
        return self

    async def __aexit__(self, *_: object) -> None:
        if self._http is None:
            return
        if self._logged_in:
            try:
                await self._http.delete(self._url("session"), params=self._cid_params())
            except Exception:  # pragma: no cover - best effort logout
                log.debug("Logout failed", exc_info=True)
        await self._http.aclose()
        self._http = None
        self._logged_in = False

    # ------------------------------------------------------------------
    # Session management
    # ------------------------------------------------------------------

    def _started(self) -> httpx.AsyncClient:
        if self._http is None:
            raise RuntimeError("Client not started — use `async with CvcueClient(...)`")
        return self._http

    def _url(self, path: str) -> str:
        return f"{self._base_url}/{path.lstrip('/')}"

    async def _discover_base_url(self) -> None:
        """Find the CV-CUE (Wireless Manager) server for this API key via Launchpad."""
        async with httpx.AsyncClient(timeout=30, transport=self._transport) as lp:
            refused = []
            for type_name in _LAUNCHPAD_TYPES:
                resp = await lp.post(
                    f"{LAUNCHPAD_URL}/session",
                    json={**session_body(self._creds, 600), "type": type_name},
                    headers={"Accept": "application/json"},
                )
                if resp.status_code not in _BAD_LOGIN:
                    break
                refused.append(resp.status_code)
            else:
                raise GatewayAuthError(f"Launchpad rejected the API key (HTTP {', then '.join(map(str, refused))})")
            resp.raise_for_status()
            log.info("Launchpad accepted the login type %s", type_name)
            services = (await lp.get(f"{LAUNCHPAD_URL}/services")).raise_for_status().json()
            try:
                await lp.delete(f"{LAUNCHPAD_URL}/session")
            except Exception:  # pragma: no cover - best effort
                log.debug("Launchpad logout failed", exc_info=True)
        entries = (services.get("data") or {}).get("customerServices") or []
        url, cid = _pick_service(entries, self._creds.cid)
        self._cid = self._creds.cid or cid
        self._base_url = f"{url}/wifi/api"
        self._url_discovered, self._url_suspect = True, False
        log.info("Discovered CV-CUE base URL via Launchpad: %s", self._base_url)

    def _cid_params(self) -> dict[str, str]:
        return {"CID": self._cid} if self._cid else {}

    async def login(self, *, force: bool = False, stale_gen: int | None = None) -> None:
        """
        Create a CV-CUE session (POST /session). Cookie is stored in the jar.
        With stale_gen, a forced re-login is skipped if another request already
        replaced that session, so concurrent 401s cause one login, not several.
        """
        http = self._started()
        async with self._lock:
            if self._logged_in and not force:
                return
            if force and stale_gen is not None and self._logged_in and self._session_gen != stale_gen:
                return
            http.cookies.clear()
            try:
                await self._login_locked(http)
            except GatewayUnavailableError:
                self._logged_in = False
                self._url_suspect = self._url_discovered
                raise
            except GatewayAuthError:
                self.auth_failed = True
                raise

    async def _login_locked(self, http: httpx.AsyncClient) -> None:
        if not self._base_url or self._url_suspect:
            try:
                await self._discover_base_url()
            except (httpx.HTTPError, ValueError) as exc:        # ValueError: the answer isn't JSON
                raise GatewayUnavailableError(f"Launchpad lookup failed: {exc}") from exc
        try:
            resp = await http.post(
                self._url("session"),
                json=session_body(self._creds, _SESSION_TIMEOUT),
                params=self._cid_params(),
            )
        except httpx.RequestError as exc:
            raise GatewayUnavailableError(
                f"Cannot reach CV-CUE at {self._base_url}: {exc}. "
                "Check CVCUE_BASE_URL (CV-CUE → System → Advanced Settings → Base URLs for APIs).",
            ) from exc
        if resp.has_redirect_location:         # says nothing about the key; a discovered URL is looked up again
            raise GatewayUnavailableError(
                f"Login to CV-CUE at {self._base_url} was redirected to {_redirect_target(resp)}. "
                "Check CVCUE_BASE_URL.", status=resp.status_code,
            )
        if resp.status_code in _REJECTED:
            raise GatewayAuthError(
                f"CV-CUE rejected the {self._creds.auth_type} credentials "
                f"(HTTP {resp.status_code})", status=resp.status_code, details=_error_body(resp),
            )
        if resp.status_code == HTTPStatus.NOT_FOUND:
            raise GatewayAuthError(
                f"POST {self._base_url}/session returned 404 — CVCUE_BASE_URL is probably "
                "missing the API path. Copy it from CV-CUE → System → Advanced Settings → "
                "Base URLs for APIs.",
            )
        if resp.is_server_error or resp.status_code == HTTPStatus.TOO_MANY_REQUESTS:
            raise GatewayUnavailableError(f"Login failed (HTTP {resp.status_code})", status=resp.status_code,
                                          details=_error_body(resp))
        if not resp.is_success:
            raise GatewayAuthError(f"Login failed (HTTP {resp.status_code})", status=resp.status_code,
                                   details=_error_body(resp))
        try:
            self.session_info = resp.json()
        except ValueError:
            self.session_info = None
        self._logged_in = True
        self._session_gen += 1
        log.info("CV-CUE session established → %s", self._base_url)

    # ------------------------------------------------------------------
    # Requests
    # ------------------------------------------------------------------

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        json: Any = None,
        version: str | int | None = None,
    ) -> Any:
        """Authenticated request with re-login on 401 and, where it is safe, retry on 429/5xx."""
        http = self._started()
        await self.login()            # may discover the customer ID used below

        query = {**self._cid_params(), **_clean_params(params)}
        headers = {"Version": str(version)} if version not in (None, "") else {}
        relogged = False
        # Only retry a write when it provably never reached CV-CUE (connect failure) or was rate-limited
        # (429). Even a DELETE isn't safe to repeat: the second one answers 404, as if nothing was deleted.
        read = method.upper() == "GET"

        attempt = 0
        while True:
            may_retry = attempt < _MAX_RETRIES - 1
            gen = self._session_gen
            try:
                resp = await http.request(method, self._url(path), params=query, json=json, headers=headers,
                                          follow_redirects=method.upper() == "GET")
            except httpx.RequestError as exc:
                log.warning("Request error (attempt %d): %s", attempt + 1, exc)
                unsent = isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))
                if not (may_retry and (read or unsent)):
                    raise GatewayUnavailableError(
                        f"{method} {path} got no answer from CV-CUE ({type(exc).__name__}: {exc})."
                        + ("" if unsent or read else _MAYBE_DONE),
                    ) from exc
                await asyncio.sleep(_RETRY_BACKOFF[attempt])
                attempt += 1
                continue

            if resp.status_code == HTTPStatus.UNAUTHORIZED and not relogged:
                log.info("Session expired — re-authenticating")
                relogged = True
                await self.login(force=True, stale_gen=gen)
                continue            # not counted as an attempt: the request itself hasn't been tried yet

            limited = resp.status_code == HTTPStatus.TOO_MANY_REQUESTS
            if limited or resp.is_server_error:
                log.warning(
                    "HTTP %d on %s %s (attempt %d/%d)",
                    resp.status_code, method, path, attempt + 1, _MAX_RETRIES,
                )
                if may_retry and (read or limited):
                    await asyncio.sleep(_RETRY_BACKOFF[attempt])
                    attempt += 1
                    continue
            return _decode(resp, method, path)

    async def get(self, path: str, **kw: Any) -> Any:
        return await self.request("GET", path, **kw)


def _decode(resp: httpx.Response, method: str, path: str) -> Any:
    """The JSON (or text) body, or GatewayError for a failed request."""
    if resp.has_redirect_location:
        raise GatewayError(
            f"CV-CUE redirected {method} {path} to {_redirect_target(resp)} (HTTP {resp.status_code}), which isn't "
            "followed for writes. It may still have been carried out: check before trying again.",
            status=resp.status_code)
    if not resp.is_success:
        maybe_done = resp.is_server_error and method.upper() != "GET"
        raise GatewayError(f"CV-CUE answered {method} {path} with HTTP {resp.status_code}."
                           + (_MAYBE_DONE if maybe_done else ""),
                           status=resp.status_code, details=_error_body(resp))
    if resp.headers.get("Deprecated", "").lower() == "yes":
        log.info("CV-CUE marked %s %s as deprecated", method, path)
    if resp.status_code == HTTPStatus.NO_CONTENT or not resp.content:
        return None
    try:
        return resp.json()
    except ValueError:
        return _binary_note(resp) if _is_binary(resp) else resp.text


def _redirect_target(resp: httpx.Response) -> str:
    """Where a redirect points, without the query string: it can carry a token."""
    return str(resp.url.join(resp.headers["Location"]).copy_with(query=None, fragment=None, userinfo=b""))


def _error_body(resp: httpx.Response) -> Any:
    """CV-CUE's explanation. JSON stays structured, so that secrets in it can be masked by field name."""
    if len(resp.text) > _MAX_ERROR_BODY:
        return f"(omitted: {len(resp.text):,} characters)"
    try:
        return resp.json()
    except ValueError:
        return resp.text or None


def _is_binary(resp: httpx.Response) -> bool:
    content_type = resp.headers.get("Content-Type", "").lower()
    return content_type.startswith(_BINARY_TYPES) or b"\0" in resp.content[:1024]


def _binary_note(resp: httpx.Response) -> dict:
    return {"binary": True, "content_type": resp.headers.get("Content-Type", ""), "bytes": len(resp.content),
            "note": "A binary file, which can't be shown here. Download it from the CV-CUE web interface."}


def _clean_params(params: dict[str, Any] | None) -> dict[str, Any]:
    """Drop None values and render booleans the way the Java backend expects."""
    out: dict[str, Any] = {}
    for k, v in (params or {}).items():
        if v is None or v == []:
            continue
        if isinstance(v, bool):
            out[k] = "true" if v else "false"
        elif isinstance(v, (list, tuple)):
            out[k] = ["true" if x is True else "false" if x is False else x for x in v]
        else:
            out[k] = v
    return out
