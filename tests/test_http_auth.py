"""The shared token of the local server's HTTP mode."""

import pytest
from starlette.testclient import TestClient

from cvcue_mcp.bootstrap.local import create_server, http_app
from cvcue_mcp.config.local import ServerConfig, load_config
from cvcue_mcp.domain.tenancy.credentials import CvcueCredentials

TOKEN = "s3cret-token"
CREDENTIALS = CvcueCredentials(base_url="https://x.srv.wifi.arista.com/wifi/api", key_id="K", key_value="V")
INITIALIZE = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}}


def initialize(server_token: str, authorization: str | None) -> int:
    headers = {"Accept": "application/json, text/event-stream"}
    if authorization is not None:
        headers["Authorization"] = authorization
    mcp = create_server(ServerConfig(CREDENTIALS, http_host="10.0.0.5"))
    with TestClient(http_app(mcp, server_token), base_url="http://10.0.0.5:8000") as client:
        response = client.post("/mcp", json=INITIALIZE, headers=headers)
    if response.status_code == 401:
        assert response.headers["WWW-Authenticate"] == "Bearer"
    return response.status_code


@pytest.mark.parametrize(("authorization", "status"), [
    (f"Bearer {TOKEN}", 200),
    (f"bearer {TOKEN}", 200),
    (None, 401),
    ("Bearer", 401),
    ("Bearer wrong", 401),
    (f"Basic {TOKEN}", 401),
    (TOKEN, 401),
])
def test_only_the_shared_token_is_let_in(authorization: str | None, status: int) -> None:
    assert initialize(TOKEN, authorization) == status


def test_without_a_token_http_mode_stays_open() -> None:
    assert initialize("", None) == 200


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setenv("CVCUE_KEY_ID", "K")
    monkeypatch.setenv("CVCUE_KEY_VALUE", "V")
    monkeypatch.delenv("MCP_AUTH_TOKEN", raising=False)
    return monkeypatch


def test_the_token_comes_from_the_environment_and_is_not_shown(env: pytest.MonkeyPatch) -> None:
    env.setenv("MCP_AUTH_TOKEN", TOKEN)
    config = load_config()
    assert config.http_auth_token == TOKEN
    assert TOKEN not in repr(config)


def test_a_blank_token_refuses_to_start(env: pytest.MonkeyPatch) -> None:
    env.setenv("MCP_AUTH_TOKEN", " ")
    with pytest.raises(SystemExit, match="MCP_AUTH_TOKEN"):
        load_config()
