"""Session and system tools."""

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
