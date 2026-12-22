"""How the network feels to its users: application experience and client connectivity tests."""

from __future__ import annotations

from typing import Any

from .locations import with_flat_location
from .records import counts, pick
from .timestamps import epoch_ms, iso

# Fields Arista deprecated, and what replaces them. Older servers only send the old ones.
_REPLACED = {
    "noOfSecondsOfGoodApplicationExperience": "noOfMillisOfGoodApplicationExperience",
    "noOfSecondsOfBadApplicationExperience": "noOfMillisOfBadApplicationExperience",
    "avgPercentBadTime": "avgPercentBadTimeMillis",
}
_TEST_FIELDS = (
    "sessionId", "sessionName", "sessionStatus", "result", "failureReasonCode", "startTime", "stopTime", "ssid",
    "testProfileName", "targetApName", "targetAPMac", "targetAPProtocol", "targetApRssi", "clientName",
    "sessionType", "scheduleName", "locationId",
)
_METRIC_SUFFIXES = ("InMillis", "InMbps", "InKbps", "InFps", "Percent", "MOS")


def _bad_time(app: dict) -> float:
    return app.get("avgPercentBadTimeMillis", app.get("avgPercentBadTime")) or 0


def application_health(apps: list[dict]) -> list[dict]:
    """Applications with the largest share of poor experience first, without the superseded fields."""
    return [{k: v for k, v in app.items() if _REPLACED.get(k) not in app}
            for app in sorted(apps, key=_bad_time, reverse=True)]


def connectivity_tests(sessions: list[dict], details: list[dict], since_ms: int) -> list[dict]:
    """Tests started since then, newest first, each with the measurements CV-CUE took for it."""
    metrics = {d.get("sessionId"): {k: v for k, v in d.items() if k.endswith(_METRIC_SUFFIXES) and v is not None}
               for d in details}
    recent = [s for s in sessions if (epoch_ms(s.get("startTime")) or 0) >= since_ms]
    recent.sort(key=lambda s: epoch_ms(s["startTime"]) or 0, reverse=True)
    return [_test_summary(s, metrics.get(s.get("sessionId")) or {}) for s in recent]


def _test_summary(session: dict, metrics: dict) -> dict:
    out: dict[str, Any] = with_flat_location(pick(session, _TEST_FIELDS))
    out = {k: iso(v) if k in ("startTime", "stopTime") else v for k, v in out.items()}
    return {**out, "metrics": metrics} if metrics else out


def tests_rollup(tests: list[dict]) -> dict:
    return {
        "by_result": counts(tests, lambda t: t.get("result") or t.get("sessionStatus")),
        "failures_by_ssid": counts([t for t in tests if t.get("result") not in (None, "SUCCESS")], "ssid"),
    }
