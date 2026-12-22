"""Connection tools (hosted app, signed-in users)."""

from typing import Annotated

from pydantic import Field

from ....application.caller import CurrentCaller
from ....application.hosted.connections import ConnectionService
from ....application.outcome import Outcome
from ..toolkit import Effect, Toolbox


def register(toolbox: Toolbox, connections: ConnectionService, current_caller: CurrentCaller,
             dashboard_url: str) -> None:
    tool = toolbox.group("Connections (hosted, signed-in users)")

    @tool("List connections")
    async def cvcue_list_connections() -> dict:
        """
        List your saved CV-CUE connections (signed-in users only) and which one is in use.
        Use cvcue_use_connection to switch before working on another CV-CUE account.
        """
        caller = current_caller()
        user_id = caller.require_user()
        return {
            "in_use": caller.connection,
            "connections": [{"name": c.name, "default": c.is_default, "key_id": c.key_id_masked,
                             "server": c.base_url or "auto", "writes": connections.writes_effective(c),
                             "write_guard": c.write_guard, "last_test_ok": c.last_test_ok}
                            for c in await connections.list(user_id)],
            "manage": dashboard_url,
        }

    @tool("Switch connection", Effect.SETTINGS)
    async def cvcue_use_connection(
        name: Annotated[str, Field(description="Connection name from cvcue_list_connections (case-insensitive)")],
    ) -> Outcome:
        """
        Make another saved connection the default. Takes effect from the NEXT tool call
        (the current call still used the previous connection).
        """
        conn = await connections.use(current_caller().require_user(), name)
        return Outcome({"default": conn.name}, f"Now using '{conn.name}' for subsequent calls")
