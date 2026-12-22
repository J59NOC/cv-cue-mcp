"""
API discovery + execute tools (code mode).

Gives the LLM the FULL CV-CUE API without
registering hundreds of tools:

  1. cvcue_api_modules  → browse modules (aps, clients, configuration, ...)
  2. cvcue_api_search   → find endpoints by keyword
  3. cvcue_api_schema   → request/response schema (with $refs resolved)
  4. cvcue_api_read     → GET any endpoint
     cvcue_api_write    → call any other endpoint
"""

from typing import Annotated, Literal

from pydantic import Field

from ....application.api_explorer import ApiExplorerService
from ....application.outcome import Outcome
from ..params import ConfirmToken
from ..toolkit import Effect, Toolbox

ApiPath = Annotated[str, Field(description="API path, e.g. '/manageddevices/aps' or '/clients/{macaddress}/snapshots'")]
PathParams = Annotated[dict | None, Field(description="Substitutions for {placeholders} in path")]
QueryParams = Annotated[dict | None, Field(description="Query parameters (lists become repeated params)")]
ApiVersion = Annotated[str | None, Field(description="Module API Version header (default: server latest)")]


def register(toolbox: Toolbox, api: ApiExplorerService) -> None:
    tool = toolbox.group("Full API")

    @tool("List API modules")
    async def cvcue_api_modules() -> dict:
        """
        List the CV-CUE API modules with operation counts (step 1 of API discovery).

        Modules group related resources: session, locations, manageddevices (your APs),
        aps (all detected APs incl. rogues), clients, configuration (policies),
        deviceconfiguration (SSID/role/RADIUS profiles, device templates), events,
        troubleshooting, system, reports, analytics, switches, users, ...
        Pass a module name as `module` to cvcue_api_search.
        """
        return api.modules()

    @tool("Search API")
    async def cvcue_api_search(
        keyword: Annotated[str, Field(description="Search term, e.g. 'reboot', 'ssid', 'packet capture', 'rogue'")],
        module: Annotated[str | None, Field(description="Optional module filter (from cvcue_api_modules)")] = None,
        method_filter: Annotated[Literal["GET", "POST", "PUT", "PATCH", "DELETE"] | None, Field(
            description="Only this HTTP method")] = None,
        limit: Annotated[int, Field(description="Max results", ge=1)] = 40,
    ) -> dict:
        """
        Search CV-CUE API endpoints (step 2 of API discovery).

        Matches every word of `keyword` against path, operationId, summary and
        description. Use cvcue_api_schema on a result before calling it.
        `deprecated` marks endpoints Arista is retiring (listed last; prefer another one)
        and `limitation` those the API tools can't fully serve.
        """
        return api.search(keyword, module, method_filter, limit)

    @tool("Show API endpoint schema")
    async def cvcue_api_schema(
        path: Annotated[str, Field(description=(
            "API path exactly as in search results, e.g. '/clients/{macaddress}/associationhistory'"
        ))],
        method: Annotated[Literal["GET", "POST", "PUT", "PATCH", "DELETE"], Field(description="HTTP method")] = "GET",
        ref_depth: Annotated[int, Field(description="How deep to inline $ref schemas", ge=0, le=6)] = 3,
    ) -> dict:
        """
        Get parameters, request body and response schema for one endpoint
        (step 3 of API discovery). Component $refs are inlined up to ref_depth.

        Also returns `caveats` (live-tested quirks the spec doesn't state) and
        `your_notes` (quirks saved earlier with cvcue_save_endpoint_note). Read both
        before calling the endpoint.
        """
        return await api.schema(path, method, ref_depth)

    @tool("Call an API read endpoint")
    async def cvcue_api_read(
        *,
        path: ApiPath,
        path_params: PathParams = None,
        query_params: QueryParams = None,
        body: Annotated[dict | list | None, Field(description=(
            "JSON filter, only for the few GET endpoints whose schema has a requestBody"
        ))] = None,
        version: ApiVersion = None,
    ) -> Outcome:
        """
        GET any CV-CUE API endpoint (step 4 of API discovery). Never changes anything.

        Paths are relative to the API base URL (…/wifi/api). Most list endpoints
        page with startindex (0-based offset) + pagesize, and accept locationid
        to scope results to a location subtree (see cvcue_list_locations).

        Examples:
          /system/version
          /manageddevices/aps   query_params={"pagesize": 20, "active": true}
          /clients/{macaddress}/associationhistory  path_params={"macaddress": "AA:BB:CC:DD:EE:FF"}
          /troubleshooting/clientevents  query_params={"fromtime": <epoch ms>, "pagesize": 50}

        Large responses: many GETs accept fields=[...] for a selective fetch (a field
        that doesn't support it fails with SELECTIVE_FETCH_OR_UPDATE_NOT_SUPPORTED_FOR_FIELD
        — drop that field and retry). /deviceconfiguration/devicetemplates is huge unless
        you pass modelspecific=false. Oversized results are refused with a shape preview.

        CSV and plain-text endpoints return text; binary downloads are only described.
        Secret values (passphrases, RADIUS secrets...) come back as ***REDACTED***.
        """
        return await api.read(path, path_params=path_params, query_params=query_params, body=body, version=version)

    @tool("Call an API write endpoint", Effect.DESTRUCTIVE)
    async def cvcue_api_write(
        *,
        method: Annotated[Literal["POST", "PUT", "PATCH", "DELETE"], Field(description="HTTP method")],
        path: ApiPath,
        path_params: PathParams = None,
        query_params: QueryParams = None,
        body: Annotated[dict | list | str | None, Field(description="JSON request body")] = None,
        version: ApiVersion = None,
        confirm_token: ConfirmToken = None,
    ) -> Outcome:
        """
        Call any CV-CUE API endpoint that isn't a GET. Prefer a curated tool where there is one.
        Requires writes to be enabled for this connection.

        If write guard is on, the first attempt returns status "confirm_required" with a preview
        and a confirm_token instead of writing: show it to the user and, after an explicit yes,
        repeat the identical call with confirm_token.

        Never send the ***REDACTED*** placeholder back: omit the field or supply the real value.
        File uploads (imports, certificates, images) aren't supported.
        """
        return await api.write(
            method, path, path_params=path_params, query_params=query_params, body=body, version=version,
            confirm_token=confirm_token,
        )
