"""Ports: what every server's use cases need from the outside world. Infrastructure implements them."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol

from ..domain.catalog.api_catalog import ApiCatalog


class CvcueGateway(Protocol):
    """
    An authenticated connection to one CV-CUE account's REST API. Failures are GatewayErrors.
    Services only read, with get(). request() can change the network, so only WriteGate calls it
    (tests/test_architecture.py checks this).
    """

    @property
    def base_url(self) -> str: ...

    async def get(self, path: str, *, params: dict[str, Any] | None = None, json: Any = None,
                  version: str | None = None) -> Any: ...
    async def request(self, method: str, path: str, *, params: dict[str, Any] | None = None, json: Any = None,
                      version: str | None = None) -> Any: ...


CatalogProvider = Callable[[], "ApiCatalog | None"]          # None: the spec could not be loaded
