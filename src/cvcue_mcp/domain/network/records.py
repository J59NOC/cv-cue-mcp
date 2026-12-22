"""
Helpers for raw CV-CUE records. Records stay plain dicts so that fields we don't
know about survive; the classes in this package wrap them to add meaning.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from typing import Any


def pick(record: Any, fields: tuple[str, ...]) -> Any:
    """The named fields that are present and not empty."""
    if not isinstance(record, dict):
        return record
    return {f: record[f] for f in fields if f in record and record[f] not in (None, "", [])}


def counts(rows: list[dict], key: str | Callable[[dict], Any], top: int = 15) -> dict[str, int]:
    getter = key if callable(key) else (lambda r: r.get(key))
    c = Counter(str(getter(r)) for r in rows if getter(r) not in (None, ""))
    return dict(c.most_common(top))


def tally(values: list[Any], top: int = 15) -> dict[str, int]:
    """counts() for plain values."""
    return dict(Counter(str(v) for v in values if v not in (None, "")).most_common(top))
