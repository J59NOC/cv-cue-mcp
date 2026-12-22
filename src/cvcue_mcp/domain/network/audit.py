"""CV-CUE's audit log: who did what on the server. The API returns it as a CSV file."""

from __future__ import annotations

import csv
import io
from datetime import UTC, datetime
from typing import Any

_DATE_FORMAT = "%b %d, %Y %I:%M:%S %p"     # Aug 4, 2020 3:38:10 AM, in GMT


def _date(entry: dict) -> datetime | None:
    raw = next((v for k, v in entry.items() if k.startswith("Date")), "")
    try:
        # split() also normalises the narrow no-break space newer Java versions put before AM/PM
        return datetime.strptime(" ".join(raw.split()), _DATE_FORMAT).replace(tzinfo=UTC)
    except ValueError:
        return None


def parse_audit_log(text: Any) -> list[dict]:
    """One dict per entry, keyed by the file's own headers, newest first when every date is readable."""
    if not isinstance(text, str):
        return []
    rows = csv.DictReader(io.StringIO(text.removeprefix("\ufeff"), newline=""), restkey="", restval="")
    entries = [{k: v for k, v in row.items() if k and v} for row in rows]
    dates = [_date(e) for e in entries]
    if None in dates:
        return entries
    return [e for _, e in sorted(zip(dates, entries, strict=True), key=lambda pair: pair[0], reverse=True)]


def mentions(entry: dict, text: str) -> bool:
    return any(text.lower() in v.lower() for v in entry.values())
