"""WIPS: APs the sensors detect on the air, and how they are classified."""

from __future__ import annotations

from dataclasses import dataclass

from .locations import with_flat_location
from .records import counts, pick, tally

DETECTED_AP_FIELDS = (
    "boxId", "name", "boxMacaddress", "group", "activeStatus", "active", "vendorName", "ssids",
    "bestSignalStrength", "numAssocClients", "banned", "suspicious", "misconfigured", "guest",
    "nonCompliant", "manuallyClassified", "locationId", "ipAddress",
)
ROGUE = "ROGUE"
AP_GROUPS = ("AUTHORIZED", ROGUE, "EXTERNAL", "UNCATEGORIZED")


@dataclass(frozen=True)
class DetectedAp:
    record: dict

    @property
    def has_clients(self) -> bool:
        return (self.record.get("numAssocClients") or 0) > 0

    @property
    def ssids(self) -> list[str]:
        return [s for s in (self.record.get("ssids") or []) if isinstance(s, str)]

    def summary(self) -> dict:
        return with_flat_location(pick(self.record, DETECTED_AP_FIELDS))


def rogue_overview(totals_by_group: dict[str, int], rogues: list[DetectedAp]) -> dict:
    return {
        "active_detected_aps_by_group": totals_by_group,
        "rogues_with_clients": [ap.summary() for ap in rogues if ap.has_clients][:25],
        "rogue_vendors": counts([ap.record for ap in rogues], "vendorName"),
        "rogue_ssids": tally([s for ap in rogues for s in ap.ssids]),
    }
