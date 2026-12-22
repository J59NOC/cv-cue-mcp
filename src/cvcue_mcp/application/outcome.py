"""What a use case hands back when it has something to say besides the data."""

from __future__ import annotations

from typing import Any, NamedTuple


class Outcome(NamedTuple):
    data: Any
    message: str = ""
