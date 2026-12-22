"""Connection tools (hosted app, signed-in users)."""

from typing import Annotated

from pydantic import Field

from ....application.hosted.caller import current_caller
from ....application.hosted.connections import ConnectionService
from ..toolkit import ToolRegistrar, err, ok


def register(tool: ToolRegistrar, connections: ConnectionService, dashboard_url: str) -> None:

    @tool
    async def cvcue_list_connections() -> dict:
        """
        List your saved CV-CUE connections (signed-in users only) and which one is in use.
        Use cvcue_use_connection to switch before working on another CV-CUE account.
        """
        caller = current_caller()
        if not caller or not caller.user_id:
            return err("Connections are only available when signed in through OAuth (not with a raw API key).")
        return ok({
            "in_use": caller.connection,
            "connections": [{"name": c.name, "default": c.is_default, "key_id": c.key_id_masked,
                             "server": c.base_url or "auto", "writes": connections.writes_effective(c),
                             "write_guard": c.write_guard, "last_test_ok": c.last_test_ok}
                            for c in await connections.list(caller.user_id)],
            "manage": dashboard_url,
        })

    @tool
    async def cvcue_use_connection(
        name: Annotated[str, Field(description="Connection name from cvcue_list_connections (case-insensitive)")],
    ) -> dict:
        """
        Make another saved connection the default. Takes effect from the NEXT tool call
        (the current call still used the previous connection).
        """
        caller = current_caller()
        if not caller or not caller.user_id:
            return err("Connections are only available when signed in through OAuth.")
        conn = await connections.use(caller.user_id, name)
        return ok({"default": conn.name}, f"Now using '{conn.name}' for subsequent calls")
