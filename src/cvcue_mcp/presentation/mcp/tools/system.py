"""Session and system tools."""

from typing import Annotated

from pydantic import Field

from ....application.system import SystemService
from ..params import Hours
from ..toolkit import Toolbox


def register(toolbox: Toolbox, system: SystemService) -> None:
    tool = toolbox.group("Session and system")

    @tool("Show session")
    async def cvcue_session_info() -> dict:
        """
        Show the current CV-CUE API session: logged-in key/user, role, customer,
        timezone and allowed locations, plus the server base URL and version.
        Good first call to confirm connectivity.
        """
        return await system.session_info()

    @tool("Show server info")
    async def cvcue_server_info() -> dict:
        """
        CV-CUE server version, supported API module versions and server health.
        Use to check whether an endpoint/version is available on this server.
        """
        return await system.server_info()

    @tool("Read audit log")
    async def cvcue_audit_log(
        hours: Hours = 24,
        text: Annotated[str | None, Field(description=(
            "Only entries containing this text in any column: a login name, host, type, message..."
        ))] = None,
        limit: Annotated[int, Field(description="Max entries", ge=1, le=500)] = 100,
    ) -> dict:
        """
        Who did what in CV-CUE: logins and configuration changes with date (GMT), user,
        role, host, type, status and message, newest first. `total` counts every match in
        the window. The key's role must be allowed to read audit logs.
        """
        return await system.audit_log(hours, text=text, limit=limit)
