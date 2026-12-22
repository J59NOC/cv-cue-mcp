"""
How use cases become MCP tools.

Every tool returns an envelope so the LLM always gets the same {ok, data, message}
structure (same contract as the RUCKUS One MCP).
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any

from mcp.server.fastmcp import FastMCP

from ...domain.errors import DomainError, WritesDisabledError
from ...domain.safety.redaction import redact
from ...domain.safety.write_guard import ConfirmationRequiredError

log = logging.getLogger(__name__)

Tool = Callable[..., Awaitable[dict]]

CONFIRM_HELP = ("Only when write guard asked for it: the confirm_token from the preview, "
                      "sent after the user approved. Leave empty otherwise.")

WRITES_DISABLED_HELP = (
    "Write operations are disabled for this connection. Local server: set CVCUE_ENABLE_WRITES=true "
    "in its environment (or .env). Hosted server: send the header 'X-CVCUE-Enable-Writes: true' "
    "(only honoured if the operator allows writes)."
)


def ok(data: Any, message: str = "") -> dict[str, Any]:
    return {"ok": True, "data": data, "message": message}


def err(message: str, status: int = 0, data: Any = None) -> dict[str, Any]:
    return {"ok": False, "data": data, "message": message, "status": status}


def confirm_required(exc: ConfirmationRequiredError) -> dict[str, Any]:
    lead = ("That confirm_token is expired or doesn't match this exact request, so nothing was sent. "
            if exc.token_rejected else "Nothing was sent yet: write guard is on for this connection. ")
    p = exc.preview
    return {
        "ok": False,
        "status": 0,
        "message": "confirm_required — " + lead + "Show the user the preview (action, target, request), "
                   "wait for an explicit yes in the conversation, then repeat the IDENTICAL call adding "
                   "confirm_token. Any change to the call needs a new preview.",
        "data": {"guard": {
            "action": p.action,
            "target": p.target,
            "request": p.request,
            "confirm_token": p.confirm_token,
            "expires_in_seconds": p.expires_in_seconds,
        }},
    }


class ToolRegistrar:
    """
    Decorator that registers an MCP tool. It masks secrets in results (unless the
    operator turned that off) and turns every exception into an error envelope.
    """

    def __init__(self, mcp: FastMCP, *, redact_secrets: bool = True) -> None:
        self._mcp = mcp
        self._redact = redact_secrets

    def __call__(self, fn: Tool) -> Tool:
        @wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> dict:
            try:
                result = await fn(*args, **kwargs)
            except WritesDisabledError:
                return err(WRITES_DISABLED_HELP)
            except ConfirmationRequiredError as exc:
                return confirm_required(exc)
            except DomainError as exc:
                return err(str(exc), exc.status, exc.data)
            except Exception as exc:       # surfaced to the LLM
                log.debug("Tool %s failed", fn.__name__, exc_info=True)
                return err(f"{type(exc).__name__}: {exc}", getattr(exc, "status", 0))
            return {**result, "data": redact(result["data"])} if self._redact else result

        self._mcp.tool()(wrapper)
        return wrapper
