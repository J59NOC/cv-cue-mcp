"""Session and system tools."""

from typing import Annotated

from pydantic import Field

from ....application.system import SystemService
from ..toolkit import ToolRegistrar, ok


def register(tool: ToolRegistrar, system: SystemService) -> None:

    @tool
    async def cvcue_session_info() -> dict:
        """
        Show the current CV-CUE API session: logged-in key/user, role, customer,
        timezone and allowed locations, plus the server base URL and version.
        Good first call to confirm connectivity.
        """
        return ok(await system.session_info())

    @tool
    async def cvcue_server_info() -> dict:
        """
        CV-CUE server version, supported API module versions and server health.
        Use to check whether an endpoint/version is available on this server.
        """
        return ok(await system.server_info())

    @tool
    async def cvcue_audit_log(
        hours: Annotated[float, Field(description="Look-back window in hours (default 24)")] = 24,
        text: Annotated[str | None, Field(description=(
            "Only entries containing this text in any column: a login name, host, type, message..."
        ))] = None,
        limit: Annotated[int, Field(description="Max entries (default 100, max 500)")] = 100,
    ) -> dict:
        """
        Who did what in CV-CUE: logins and configuration changes with date (GMT), user,
        role, host, type, status and message, newest first. `total` counts every match in
        the window. The key's role must be allowed to read audit logs.
        """
        return ok(await system.audit_log(hours, text=text, limit=limit))
