"""What MCP clients can rely on: tool metadata, input checks and the shape of results."""

import re
from collections.abc import Callable

import httpx
import pytest

from cvcue_mcp.bootstrap.hosted import build_app
from cvcue_mcp.config.hosted import HostedSettings
from cvcue_mcp.config.tools import ToolSettings
from cvcue_mcp.domain.safety.redaction import REDACTED
from cvcue_mcp.infrastructure.persistence.cipher import Cipher
from cvcue_mcp.presentation.mcp.instructions import HOSTED_NOTE, render_instructions
from cvcue_mcp.presentation.mcp.prompts import PROMPTS
from cvcue_mcp.presentation.mcp.toolkit import Toolbox

from .test_tools import call, server

WRITES = {"cvcue_create_location", "cvcue_delete_location", "cvcue_reboot_aps", "cvcue_disconnect_client",
          "cvcue_delete_ssid", "cvcue_api_write"}
SETTINGS = {"cvcue_use_connection", "cvcue_save_endpoint_note", "cvcue_delete_endpoint_note"}
MAC = "AA:BB:CC:DD:EE:FF"


@pytest.fixture(scope="module")
def toolbox() -> Toolbox:
    """The hosted app's tools: the local server's and a few more."""
    return build_app(HostedSettings(master_key=Cipher.generate_key(), session_secret="s", db_path=":memory:")).toolbox


def upstream(status: int, body: object, sent: list | None = None) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/session"):
            return httpx.Response(200, json={})
        if sent is not None:
            sent.append(request)
        return httpx.Response(status, json=body)
    return handler


def test_every_tool_says_what_it_can_change(toolbox: Toolbox) -> None:
    hints = {s.name: s.tool.annotations for s in toolbox.specs}
    assert {n for n, a in hints.items() if not a.readOnlyHint} == WRITES | SETTINGS
    assert {n for n, a in hints.items() if a.destructiveHint} == WRITES - {"cvcue_create_location"}
    assert {s.name for s in toolbox.specs if s.effect.changes_network} == WRITES
    assert {s.name for s in toolbox.specs if "confirm_token" in s.tool.parameters["properties"]} == WRITES
    assert all(s.tool.title for s in toolbox.specs)


def test_texts_only_name_tools_that_exist(toolbox: Toolbox) -> None:
    names = {s.name for s in toolbox.specs}
    texts = [render_instructions(toolbox), HOSTED_NOTE, *(s.tool.description for s in toolbox.specs)]
    mentioned = set(re.findall(r"cvcue_[a-z_]+[a-z]", " ".join(texts)))
    assert mentioned == names
    assert not names & {name for name, *_ in PROMPTS}


@pytest.mark.parametrize("args", [{"locaton_id": 5}, {"page_size": -5}, {"page_size": 501}, {"start": -1}])
async def test_bad_arguments_are_refused_before_anything_is_sent(args: dict) -> None:
    sent = []
    d = await call(server(upstream(200, [], sent)), "cvcue_list_aps", args)
    assert d["error"]["code"] == "invalid_arguments"
    assert sent == []


async def test_upstream_errors_carry_the_explanation_with_secrets_masked() -> None:
    body = {"errorCode": "BAD_FIELD", "rejected": {"pskPassphrase": "hunter2"}}
    d = await call(server(upstream(400, body)), "cvcue_api_read", {"path": "/x"})
    assert d["error"] == {"code": "upstream_error", "http_status": 400,
                          "details": {"errorCode": "BAD_FIELD", "rejected": {"pskPassphrase": REDACTED}}}
    assert "hunter2" not in str(d)


async def test_a_write_that_worked_is_never_reported_as_failed() -> None:
    mcp = server(upstream(200, ["x" * 100] * 10), enable_writes=True, tools=ToolSettings(max_response_chars=500))
    assert (await call(mcp, "cvcue_api_read", {"path": "/x"}))["error"]["code"] == "response_too_large"
    d = await call(mcp, "cvcue_api_write", {"method": "PUT", "path": "/x", "body": {}})
    assert (d["status"], d["data"]["shape"]["length"]) == ("ok", 10)


async def test_the_approved_preview_is_the_request_that_is_sent() -> None:
    sent = []
    mcp = server(upstream(200, {}, sent), enable_writes=True, write_guard=True)
    args = {"method": "PUT", "path": "/things/{id}", "path_params": {"id": 7}, "query_params": {"force": "yes"},
            "body": {"pskPassphrase": "new-one"}, "version": "3"}
    d = await call(mcp, "cvcue_api_write", args)
    assert d["data"]["request"] == {"method": "PUT", "path": "/things/7", "query": {"force": "yes"},
                                    "body": {"pskPassphrase": "new-one"}, "version": "3"}
    assert sent == []
    assert (await call(mcp, "cvcue_api_write", {**args, "confirm_token": d["data"]["confirm_token"]}))["status"] == "ok"
    (request,) = sent
    assert (request.method, request.url.path) == ("PUT", "/wifi/api/things/7")
    assert (request.url.params["force"], request.headers["version"]) == ("yes", "3")
    assert request.content == b'{"pskPassphrase":"new-one"}'


async def test_a_lost_answer_to_a_write_says_it_may_have_happened() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/session"):
            return httpx.Response(200, json={})
        raise httpx.ReadTimeout("slow")

    d = await call(server(handler, enable_writes=True), "cvcue_disconnect_client",
                   {"mac_address": MAC, "confirm": True})
    assert d["error"]["code"] == "upstream_unavailable"
    assert "may still have been carried out" in d["message"]


async def test_a_created_location_is_reported_even_if_it_cannot_be_looked_up() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400 if request.url.path.endswith("/tree") else 200, json={})

    d = await call(server(handler, enable_writes=True), "cvcue_create_location", {"name": "New", "parent_id": 0})
    assert d["status"] == "ok"
    assert "new id not found" in d["message"]
