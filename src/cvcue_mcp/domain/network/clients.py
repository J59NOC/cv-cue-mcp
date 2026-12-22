"""Wi-Fi clients."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .locations import with_flat_location
from .records import counts, pick, tally

CLIENT_FIELDS = (
    "macAddress", "name", "userName", "ipAddress", "ipv6Addresses", "vendorName", "osType",
    "active", "vlanId", "role", "bandCapability", "bestSignalStrength", "snr", "averageDataRate",
    "poorPerformanceReasons", "captivePortalAuthStatus", "securityType", "locationId",
    "latestAssociatedApLocationId", "banned", "misbehaving", "sticky", "mloMode", "group",
)
RADIO_FIELDS = (
    "ssid", "associatedAPName", "associatedApMac", "signalStrength", "protocol", "channel",
    "uplinkDataRate", "downlinkDataRate", "uplinkUsage", "downlinkUsage", "retryRate",
    "upSince", "connectionStatus", "smartDeviceTypeName", "misbehavingReason",
)


_WEAKEST_RSSI = -120
_SIGNAL_LEVELS = (          # lowest dBm of each level, best first
    (-60, "excellent (>= -60 dBm)"),
    (-70, "good (-60..-70 dBm)"),
    (-80, "fair (-70..-80 dBm)"),
)


def _valid_rssi(v: Any) -> bool:
    # CV-CUE uses 0 and -5000 as "no reading" placeholders
    return isinstance(v, (int, float)) and _WEAKEST_RSSI <= v < 0


@dataclass(frozen=True)
class WifiClient:
    record: dict

    @property
    def radio(self) -> dict:
        return self.record.get("radio") or {}

    @property
    def is_on_managed_ap(self) -> bool:
        """False for devices the WIPS sensors only overhear (usually neighbours')."""
        return (self.radio.get("assocManagedDeviceBoxId") or 0) > 0

    @property
    def poor_performance_reasons(self) -> list[str]:
        return self.record.get("poorPerformanceReasons") or []

    @property
    def signal_quality(self) -> str | None:
        rssi = self.radio.get("signalStrength")
        if not _valid_rssi(rssi):
            rssi = self.record.get("bestSignalStrength")
        if not _valid_rssi(rssi):
            return None
        return next((level for floor, level in _SIGNAL_LEVELS if rssi >= floor), "poor (< -80 dBm)")

    def summary(self) -> dict:
        out = with_flat_location(pick(self.record, CLIENT_FIELDS), "locationId", "latestAssociatedApLocationId")
        if isinstance(self.record.get("radio"), dict):
            out.update(pick(self.radio, RADIO_FIELDS))
        return out


def client_health(detected: list[WifiClient]) -> dict:
    """Rollup of clients on managed APs; overheard devices are only counted."""
    connected = [c for c in detected if c.is_on_managed_ap]
    others = [c for c in detected if not c.is_on_managed_ap]
    rows = [c.record for c in connected]
    poor = [c for c in connected if c.poor_performance_reasons]

    def by_radio(key: str) -> dict[str, int]:
        return tally([c.radio.get(key) for c in connected])

    return {
        "connected_clients": len(connected),
        "detected_not_connected": len(others),
        "detected_by_group": counts([c.record for c in others], "group"),
        "by_ssid": by_radio("ssid"),
        "by_ap": by_radio("associatedAPName"),
        "by_protocol": by_radio("protocol"),
        "by_os": counts(rows, "osType"),
        "by_vendor": counts(rows, "vendorName"),
        "by_signal": tally([c.signal_quality for c in connected]),
        "poor_performance_count": len(poor),
        "poor_performance_reasons": tally([r for c in poor for r in c.poor_performance_reasons]),
        "poor_performance_clients": [c.summary() for c in poor[:25]],
    }
