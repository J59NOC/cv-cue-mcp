"""Managed access points (Arista APs)."""

from __future__ import annotations

from dataclasses import dataclass

from .locations import loc_id, with_flat_location
from .records import counts, pick
from .timestamps import TimeWindow, epoch_ms

AP_FIELDS = (
    "boxId", "name", "macaddress", "ipAddress", "model", "softwareVersion", "active",
    "locationId", "groupName", "templateName", "upSince", "assocCount", "upgradeStatus",
    "deviceConfigStatus", "configPushStatus", "connectionStatus", "powerSource", "meshEnabled",
    "networkTag", "deviceNote", "lastCrashedTime", "lowPowerSupply", "anyTunnelsDown",
)
RADIO_FIELDS = (
    "radioId", "macaddress", "protocol", "channel", "channelWidth", "txPower", "txPowerMode",
    "channelSelectionMode", "active", "clientCount", "noise", "rfUtilization", "frequencyBand",
    "noiseFloor", "operatingBand", "retryRate", "worstClientRssi",
)

_RECENT_CRASH_HOURS = 7 * 24     # CV-CUE keeps the time of the last crash for good


@dataclass(frozen=True)
class AccessPoint:
    record: dict

    @property
    def is_online(self) -> bool:
        return bool(self.record.get("active"))

    @property
    def client_count(self) -> int:
        return int(self.record.get("assocCount") or 0)

    @property
    def crashed_recently(self) -> bool:
        crashed = epoch_ms(self.record.get("lastCrashedTime"))
        return crashed is not None and crashed >= TimeWindow.last_hours(_RECENT_CRASH_HOURS).start_ms

    @property
    def has_problem(self) -> bool:
        r = self.record
        statuses = f"{r.get('deviceConfigStatus', '')} {r.get('configPushStatus', '')}".upper()
        return bool(
            self.crashed_recently
            or r.get("lowPowerSupply")
            or str(r.get("anyTunnelsDown", "")).upper() == "YES"
            or "FAIL" in statuses
            or "ERROR" in statuses
            or "CONFIG_IGNORED" in statuses
            or r.get("missingVlansDetected"),
        )

    def summary(self) -> dict:
        out = with_flat_location(pick(self.record, AP_FIELDS))
        radios = self.record.get("radios") or []
        if radios:
            out["radios"] = [pick(r, RADIO_FIELDS) for r in radios]
        return out

    def details(self) -> dict:
        """The full record, with a flat locationId."""
        return {**self.record, "locationId": loc_id(self.record.get("locationId"))}


def fleet_health(aps: list[AccessPoint], total: int) -> dict:
    """Health rollup over a fleet of APs."""
    rows = [ap.record for ap in aps]
    online = [ap for ap in aps if ap.is_online]
    offline = [ap for ap in aps if not ap.is_online]
    return {
        "total": total,
        "online": len(online),
        "offline": len(offline),
        "clients_associated": sum(ap.client_count for ap in aps),
        "by_model": counts(rows, "model"),
        "by_firmware": counts(rows, "softwareVersion"),
        "by_upgrade_status": counts(rows, "upgradeStatus"),
        "by_config_push_status": counts(rows, "configPushStatus"),
        "offline_aps": [
            {**pick(ap.record, ("name", "macaddress", "model", "ipAddress")),
             "locationId": loc_id(ap.record.get("locationId"))}
            for ap in offline[:50]
        ],
        "aps_with_problems": [ap.summary() for ap in aps if ap.has_problem][:50],
        "busiest_aps": [
            pick(ap.record, ("name", "macaddress", "assocCount"))
            for ap in sorted(online, key=lambda ap: -ap.client_count)[:10]
        ],
    }
