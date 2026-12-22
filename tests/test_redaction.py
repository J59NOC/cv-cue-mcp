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


def test_lists_of_secrets_and_webhook_headers_are_masked() -> None:
    assert redact({"passwords": ["a", "b"]}) == {"passwords": [REDACTED, REDACTED]}
    headers = [{"key": "Authorization", "values": ["Bearer x"]}, {"key": "Accept", "values": ["*/*"]}]
    assert redact(headers) == [{"key": "Authorization", "values": [REDACTED]}, {"key": "Accept", "values": ["*/*"]}]
