from typing import Any

import pytest

from cvcue_mcp.domain.safety.redaction import REDACTED, redact


@pytest.mark.parametrize("key", [
    "wepKey", "sharedKey", "communityString", "bearerToken", "authorizationKey", "certificateKey",
    "authToken", "remindMeLaterToken", "sessionId", "pskPassphrase", "coaSecret", "password",
])
def test_secret_fields_in_the_cvcue_spec_are_masked(key: str) -> None:
    assert redact([{"nested": {key: "s3cret"}}]) == [{"nested": {key: REDACTED}}]


@pytest.mark.parametrize(("key", "value"), [
    ("wepKeyType", "HEX"), ("certificateTag", "tag-1"), ("imageKey", "floor.png"), ("passwordLength", 12),
    ("sessionId", 66145), ("pagingSessionId", "c87bdaf0"),
    ("password", ""), ("coaSecret", None), ("sensorPassword", {"passwordExpiryDays": 30}),
])
def test_settings_are_left_alone(key: str, value: Any) -> None:
    assert redact({key: value}) == {key: value}


@pytest.mark.parametrize("key", ["SECURITY_PSK_PASSPHRASE", "SENSOR_PASSWORD"])
@pytest.mark.parametrize(("value", "masked"), [
    ("hunter22", REDACTED),
    ({"value": "hunter22", "length": 8}, {"value": REDACTED, "length": 8}),
    ([{"any": ["hunter22"]}], [{"any": [REDACTED]}]),
    ("", ""),
    (None, None),
])
def test_profile_overrides_of_secrets_are_masked(key: str, value: Any, masked: Any) -> None:
    override = {"key": key, "locationId": {"type": "locallocationid", "id": 3}, "mncSynced": False}
    assert redact([{**override, "value": value}]) == [{**override, "value": masked}]


def test_secrets_next_to_an_override_are_still_masked() -> None:
    record = {"key": "SENSOR_PASSWORD", "value": "a", "password": "b", "nested": {"coaSecret": "c"}}
    assert redact(record) == {
        "key": "SENSOR_PASSWORD", "value": REDACTED, "password": REDACTED, "nested": {"coaSecret": REDACTED}}


@pytest.mark.parametrize(("key", "value"), [
    ("VLAN_NAME", "guests"), ("PRIMARY_NTP_SERVER", "ntp.example.com"), ("SECURITY_PRIMARY_AUTH_RADIUS", 12),
])
def test_other_profile_overrides_are_left_alone(key: str, value: Any) -> None:
    assert redact({"key": key, "value": value}) == {"key": key, "value": value}


def test_lists_of_secrets_and_webhook_headers_are_masked() -> None:
    assert redact({"passwords": ["a", "b"]}) == {"passwords": [REDACTED, REDACTED]}
    headers = [{"key": "Authorization", "values": ["Bearer x"]}, {"key": "Accept", "values": ["*/*"]}]
    assert redact(headers) == [{"key": "Authorization", "values": [REDACTED]}, {"key": "Accept", "values": ["*/*"]}]
