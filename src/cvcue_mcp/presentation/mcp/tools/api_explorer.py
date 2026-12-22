"""
API discovery + execute tools (code mode).

Gives the LLM the FULL CV-CUE API (602 operations across 24 modules) without
registering hundreds of tools:

  1. cvcue_api_modules  → browse modules (aps, clients, configuration, ...)
  2. cvcue_api_search   → find endpoints by keyword
  3. cvcue_api_schema   → request/response schema (with $refs resolved)
  4. cvcue_api_execute  → call any endpoint
"""

from typing import Annotated

from pydantic import Field

from ....application.api_explorer import ApiExplorerService
from ..toolkit import CONFIRM_HELP, ToolRegistrar, ok


def register(tool: ToolRegistrar, api: ApiExplorerService) -> None:

    @tool
    async def cvcue_api_modules() -> dict:
        """
        List the CV-CUE API modules with operation counts (step 1 of API discovery).

        Modules group related resources: session, locations, manageddevices (your APs),
        aps (all detected APs incl. rogues), clients, configuration (policies),
        deviceconfiguration (SSID/role/RADIUS profiles, device templates), events,
        troubleshooting, system, reports, analytics, switches, users, ...
        Pass a module name as `module` to cvcue_api_search.
        """
        return ok(api.modules())

    @tool
    async def cvcue_api_search(
        keyword: Annotated[str, Field(description="Search term, e.g. 'reboot', 'ssid', 'packet capture', 'rogue'")],
        module: Annotated[str | None, Field(description="Optional module filter (from cvcue_api_modules)")] = None,
        method_filter: Annotated[str | None, Field(description="Optional HTTP method: GET/POST/PUT/DELETE")] = None,
        limit: Annotated[int, Field(description="Max results (default 40)")] = 40,
    ) -> dict:
        """
        Search CV-CUE API endpoints (step 2 of API discovery).

        Matches every word of `keyword` against path, operationId, summary and
        description. Use cvcue_api_schema on a result before cvcue_api_execute.
        `deprecated` marks endpoints Arista is retiring (listed last; prefer another one)
        and `limitation` those cvcue_api_execute can't fully serve.
        """
        return ok(api.search(keyword, module, method_filter, limit))

    @tool
    async def cvcue_api_schema(
        path: Annotated[str, Field(description=(
            "API path exactly as in search results, e.g. '/clients/{macaddress}/associationhistory'"
        ))],
        method: Annotated[str, Field(description="HTTP method")] = "GET",
        ref_depth: Annotated[int, Field(description="How deep to inline $ref schemas (0-6, default 3)")] = 3,
    ) -> dict:
        """
        Get parameters, request body and response schema for one endpoint
        (step 3 of API discovery). Component $refs are inlined up to ref_depth.

        Also returns `caveats` (live-tested quirks the spec doesn't state) and
        `your_notes` (quirks saved earlier with cvcue_save_endpoint_note). Read both
        before calling the endpoint.
        """
        return ok(api.schema(path, method, ref_depth))

    @tool
    async def cvcue_api_execute(
        *,
        method: Annotated[str, Field(description="HTTP method: GET, POST, PUT, DELETE")],
        path: Annotated[str, Field(description=(
            "API path, e.g. '/manageddevices/aps' or '/clients/{macaddress}/snapshots'"
        ))],
        path_params: Annotated[dict | None, Field(description="Substitutions for {placeholders} in path")] = None,
        query_params: Annotated[dict | None, Field(description=(
            "Query parameters (lists become repeated params)"
        ))] = None,
        body: Annotated[dict | list | str | None, Field(description="JSON request body for POST/PUT/DELETE")] = None,
        version: Annotated[str | None, Field(description=(
            "Optional module API Version header (default: server latest)"
        ))] = None,
        confirm_token: Annotated[str | None, Field(description=CONFIRM_HELP)] = None,
    ) -> dict:
        """
        Execute ANY CV-CUE API call (step 4 of API discovery).

        Paths are relative to the API base URL (…/wifi/api). Most list endpoints
        page with startindex (0-based offset) + pagesize, and accept locationid
        to scope results to a location subtree (see cvcue_list_locations).

        Examples:
          GET  /system/version
          GET  /manageddevices/aps   query_params={"pagesize": 20, "active": true}
          GET  /clients/{macaddress}/associationhistory  path_params={"macaddress": "AA:BB:CC:DD:EE:FF"}
          GET  /troubleshooting/clientevents  query_params={"fromtime": <epoch ms>, "pagesize": 50}

        Large responses: many GETs accept fields=[...] for a selective fetch (a field
        that doesn't support it fails with SELECTIVE_FETCH_OR_UPDATE_NOT_SUPPORTED_FOR_FIELD
        — drop that field and retry). /deviceconfiguration/devicetemplates is huge unless
        you pass modelspecific=false. Oversized results are refused with a shape preview.

        CSV and plain-text endpoints return text. File uploads (imports, certificates,
        images) aren't supported, and binary downloads are only described.

        Secret values (passphrases, RADIUS secrets...) come back as ***REDACTED***.
        Never send that placeholder back in a write body — omit the field or supply
        the real value.

        Non-GET calls require writes to be enabled for this connection. If write guard is
        on, the first attempt returns a preview and a confirm_token instead of writing:
        show it to the user and, after an explicit yes, repeat the identical call with
        confirm_token.
        """
        return ok(*await api.execute(
            method, path, path_params=path_params, query_params=query_params, body=body, version=version,
            confirm_token=confirm_token,
        ))
