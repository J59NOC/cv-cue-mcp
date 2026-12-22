"""SSID profiles (WLANs)."""

from __future__ import annotations

from dataclasses import dataclass

from .locations import loc_id

# WirelessProfile.apSecurityMode values (from the CV-CUE spec)
SECURITY_MODES = {
    0: "Open", 1: "WEP", 3: "WPA2", 4: "WPA/WPA2 mixed", 5: "Hotspot 2.0 OSEN",
    6: "WPA3", 7: "WPA2/WPA3 mixed", 8: "OWE",
}


@dataclass(frozen=True)
class SsidProfile:
    record: dict

    def summary(self) -> dict:
        p = self.record
        wp = p.get("wirelessProfile") or {}
        mode = wp.get("securityMode") if isinstance(wp.get("securityMode"), dict) else {}
        return {
            "templateId": p.get("templateId"),
            "profileName": p.get("templateName"),
            "ssid": p.get("ssid") or wp.get("ssid"),
            "enabled": wp.get("profileEnabled"),
            "broadcast": wp.get("ssidBroadcast"),
            "guest": wp.get("guestSSID"),
            "vlanId": wp.get("vlanId"),
            "security": SECURITY_MODES.get(wp.get("apSecurityMode"), wp.get("apSecurityMode")),
            "securityType": mode.get("type"),
            "eap8021x": wp.get("secAuthenticationEnabled"),
            "clientIsolation": wp.get("clientIsolation"),
            "associationLimit": wp.get("associationLimitValue"),
            "createdAtLocationId": loc_id(p.get("createdAtLocationId")),
            "description": p.get("description"),
        }
