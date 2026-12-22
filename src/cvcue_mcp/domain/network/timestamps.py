"""
CV-CUE timestamps, which are epoch milliseconds.

Some spec descriptions say microseconds; the live server rejects µs values with
START_TIME_GREATER_THAN_CURRENT_TIME, yet some records do carry µs, so reading accepts both.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

_MAX_MS = 1e14     # larger values can only be microseconds


def epoch_ms(ts: Any) -> float | None:
    """An epoch ms/µs value as milliseconds; None if it isn't a number."""
    if not isinstance(ts, (int, float)):
        return None
    return ts / 1000 if ts > _MAX_MS else ts


def iso(ts: Any) -> Any:
    """Render an epoch ms/µs timestamp as ISO-8601 UTC (passthrough otherwise)."""
    ms = epoch_ms(ts)
    if ms is None or ms <= 0:
        return ts
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ms / 1000))


@dataclass(frozen=True)
class TimeWindow:
    start_ms: int
    end_ms: int

    @classmethod
    def last_hours(cls, hours: float) -> TimeWindow:
        now = int(time.time() * 1000)
        return cls(now - int(hours * 3_600_000), now)
