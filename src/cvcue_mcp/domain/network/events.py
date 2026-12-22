"""CV-CUE events (alerts)."""

from __future__ import annotations

from dataclasses import dataclass

from .locations import with_flat_location
from .records import counts, pick
from .timestamps import epoch_ms, iso

EVENT_FIELDS = (
    "id", "eventSeverity", "category", "majorType", "intermediateType", "minorType",
    "summary", "startTime", "stopTime", "activityStatus", "readStatus", "vulnerable", "locationId",
)


@dataclass(frozen=True)
class NetworkEvent:
    record: dict

    @property
    def severity(self) -> str:
        return str(self.record.get("eventSeverity", "")).upper()

    @property
    def is_high_severity(self) -> bool:
        return self.severity in ("HIGH", "CRITICAL")

    @property
    def is_unread(self) -> bool:
        return self.record.get("readStatus") in (False, "UNREAD", 0)

    def started_before(self, cutoff_ms: int) -> bool:
        """False when the event has no usable start time."""
        started = epoch_ms(self.record.get("startTime"))
        return started is not None and started < cutoff_ms

    def mentions(self, text: str) -> bool:
        return text.lower() in str(self.record.get("summary", "")).lower()

    def summary(self) -> dict:
        out = with_flat_location(pick(self.record, EVENT_FIELDS))
        return {k: iso(v) if k in ("startTime", "stopTime") else v for k, v in out.items()}


def event_rollup(events: list[NetworkEvent]) -> dict:
    rows = [e.record for e in events]
    return {
        "by_severity": counts(rows, "eventSeverity"),
        "by_category": counts(rows, "category"),
        "by_type": counts(rows, "majorType"),
        "top_summaries": counts(rows, "summary", top=20),
        "unread": sum(1 for e in events if e.is_unread),
        "latest_high_severity": [e.summary() for e in events if e.is_high_severity][:15],
    }
