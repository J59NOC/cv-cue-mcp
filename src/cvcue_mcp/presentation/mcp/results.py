"""
What tools send back.

Every result is an object with a `status`:

  ok                {status, data, message?}
  confirm_required  {status, message, data}     nothing was sent; the user has to approve first
  error             {status, message, error}    also flagged with MCP's isError

It is sent as structured content and, for hosts that only show the model text, as JSON text.
Everything that came from CV-CUE is redacted here, so no path to the model can skip it.
"""

from __future__ import annotations

import json
from typing import Any

from mcp.types import CallToolResult, TextContent

from ...application.outcome import Outcome
from ...domain.errors import DomainError, GatewayError
from ...domain.safety.redaction import redact
from ...domain.safety.write_guard import ConfirmationRequiredError


def _result(body: dict[str, Any], *, is_error: bool = False) -> CallToolResult:
    text = json.dumps(body, ensure_ascii=False, separators=(",", ":"), default=str)
    return CallToolResult(content=[TextContent(type="text", text=text)], structuredContent=body, isError=is_error)


class ResultRenderer:
    def __init__(self, *, redact_secrets: bool) -> None:
        self._redact = redact if redact_secrets else lambda data: data

    def success(self, result: Any) -> CallToolResult:
        outcome = result if isinstance(result, Outcome) else Outcome(result)
        message = {"message": outcome.message} if outcome.message else {}
        return _result({"status": "ok", "data": self._redact(outcome.data), **message})

    def failure(self, exc: DomainError) -> CallToolResult:
        error: dict[str, Any] = {"code": exc.code}
        if isinstance(exc, GatewayError) and exc.status:
            error["http_status"] = exc.status
        if exc.details is not None:
            error["details"] = self._redact(exc.details)
        return _result({"status": "error", "message": str(exc), "error": error}, is_error=True)

    @staticmethod
    def unexpected(exc: Exception) -> CallToolResult:
        return _result({"status": "error", "message": f"{type(exc).__name__}: {exc}",
                        "error": {"code": "internal_error"}}, is_error=True)

    @staticmethod
    def confirmation(exc: ConfirmationRequiredError) -> CallToolResult:
        lead = ("That confirm_token is expired or doesn't match this exact request, so nothing was sent. "
                if exc.token_rejected else "Nothing was sent yet: write guard is on for this connection. ")
        p = exc.preview
        return _result({
            "status": "confirm_required",
            "message": lead + "Show the user the preview (action, target, request), wait for an explicit yes in "
                       "the conversation, then repeat the IDENTICAL call adding confirm_token. Any change to the "
                       "call needs a new preview.",
            # Not redacted: these are the caller's own values, and the user has to see what they approve
            "data": {"action": p.action, "target": p.target, "request": p.request,
                     "confirm_token": p.confirm_token, "expires_in_seconds": p.expires_in_seconds},
        })
