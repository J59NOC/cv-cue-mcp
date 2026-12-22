import logging

import pytest

from cvcue_mcp.__main__ import _StripQuery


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
