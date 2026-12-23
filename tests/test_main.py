import logging
import sys
from unittest.mock import Mock

import pytest
import uvicorn

from cvcue_mcp.__main__ import _StripQuery, main
from cvcue_mcp.bootstrap import local


@pytest.mark.parametrize(("args", "expected"), [
    (("1.2.3.4:5", "GET", "/consent?request=r_1", "1.1", 200), ("1.2.3.4:5", "GET", "/consent", "1.1", 200)),
    (("1.2.3.4:5", "GET", "/healthz", "1.1", 200), ("1.2.3.4:5", "GET", "/healthz", "1.1", 200)),
    (("only", "two"), ("only", "two")),
    ((), ()),
])
def test_access_log_drops_query_strings(args: tuple, expected: tuple) -> None:
    record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, "msg", args, None)
    assert _StripQuery().filter(record)
    assert record.args == expected


@pytest.mark.parametrize(("transport", "options"), [("http", []), ("stdio", ["--http"])])
def test_host_and_port_apply_however_http_was_chosen(
        monkeypatch: pytest.MonkeyPatch, transport: str, options: list[str]) -> None:
    for name, value in (("MCP_TRANSPORT", transport), ("CVCUE_KEY_ID", "K"), ("CVCUE_KEY_VALUE", "V")):
        monkeypatch.setenv(name, value)
    create = Mock()
    monkeypatch.setattr(local, "create_server", create)
    run = Mock()
    monkeypatch.setattr(uvicorn, "run", run)
    monkeypatch.setattr(sys, "argv", ["cv-cue-mcp", *options, "--host", "10.0.0.5", "--port", "9999"])
    main()
    cfg = create.call_args.args[0]
    assert (cfg.transport, cfg.http_host, cfg.http_port) == ("http", "10.0.0.5", 9999)
    run.assert_called_once()
    assert (run.call_args.kwargs["host"], run.call_args.kwargs["port"]) == ("10.0.0.5", 9999)
