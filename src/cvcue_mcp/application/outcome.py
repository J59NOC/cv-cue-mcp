"""What a use case returns when it has something to say besides the data. Otherwise it returns just the data."""

from __future__ import annotations

from typing import Any, NamedTuple


class Outcome(NamedTuple):
    data: Any
    message: str = ""
