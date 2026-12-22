"""
How use cases become MCP tools. A tool's title, group and effect are declared once, where it is
defined; annotations, the server instructions and the docs' tool reference all come from there.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import Enum
from functools import wraps
from typing import Any

from mcp.server.fastmcp.tools import Tool
from mcp.types import CallToolResult, ToolAnnotations

from ...domain.errors import DomainError
from ...domain.safety.write_guard import ConfirmationRequiredError
from .results import ResultRenderer

log = logging.getLogger(__name__)

ToolFunction = Callable[..., Awaitable[Any]]


class Effect(Enum):
    """What calling a tool can change. Clients use it to decide when to ask the user."""

    READ = "read"
    SETTINGS = "settings"            # only this server's own data (notes, which connection is in use)
    CREATE = "create"                # adds to the network
    DESTRUCTIVE = "destructive"      # interrupts, changes or deletes something on the network

    @property
    def changes_network(self) -> bool:
        return self in (Effect.CREATE, Effect.DESTRUCTIVE)

    def annotations(self) -> ToolAnnotations:
        if self is Effect.READ:
            return ToolAnnotations(readOnlyHint=True)
        return ToolAnnotations(readOnlyHint=False, destructiveHint=self is Effect.DESTRUCTIVE)


@dataclass(frozen=True)
class ToolSpec:
    group: str
    effect: Effect
    tool: Tool

    @property
    def name(self) -> str:
        return self.tool.name

    @property
    def needs_confirm(self) -> bool:
        return "confirm" in self.tool.parameters["properties"]


def _refuse_unknown_arguments(tool: Tool) -> None:
    """A misspelt filter would otherwise be dropped silently and widen the call."""
    model = tool.fn_metadata.arg_model            # what FastMCP validates calls with
    model.model_config["extra"] = "forbid"
    model.model_rebuild(force=True)
    tool.parameters["additionalProperties"] = False          # what clients see


class ToolGroup:
    """Adds related tools to a toolbox: `tool = toolbox.group("Clients")`, then `@tool("List clients")`."""

    def __init__(self, toolbox: Toolbox, name: str) -> None:
        self._toolbox = toolbox
        self._name = name

    def __call__(self, title: str, effect: Effect = Effect.READ) -> Callable[[ToolFunction], ToolFunction]:
        def add(fn: ToolFunction) -> ToolFunction:
            self._toolbox.add(fn, title=title, group=self._name, effect=effect)
            return fn
        return add


class Toolbox:
    """The tools of one server. Tool functions return data or an Outcome, and raise DomainErrors."""

    def __init__(self, results: ResultRenderer) -> None:
        self._results = results
        self.specs: list[ToolSpec] = []

    def group(self, name: str) -> ToolGroup:
        return ToolGroup(self, name)

    @property
    def tools(self) -> list[Tool]:
        return [spec.tool for spec in self.specs]

    def by_group(self) -> dict[str, list[ToolSpec]]:
        groups: dict[str, list[ToolSpec]] = {}
        for spec in self.specs:
            groups.setdefault(spec.group, []).append(spec)
        return groups

    def add(self, fn: ToolFunction, *, title: str, group: str, effect: Effect) -> None:
        results = self._results

        @wraps(fn)
        async def call(*args: Any, **kwargs: Any) -> CallToolResult:
            try:
                return results.success(await fn(*args, **kwargs))
            except ConfirmationRequiredError as exc:
                return results.confirmation(exc)
            except DomainError as exc:
                return results.failure(exc)
            except Exception as exc:       # a bug: tell the model, and keep the traceback
                log.exception("Tool %s failed", fn.__name__)
                return results.unexpected(exc)

        tool = Tool.from_function(call, title=title, annotations=effect.annotations(), structured_output=False)
        _refuse_unknown_arguments(tool)
        self.specs.append(ToolSpec(group, effect, tool))
