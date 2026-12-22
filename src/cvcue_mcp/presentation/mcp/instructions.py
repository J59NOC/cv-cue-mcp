"""Server instructions shown to the model."""

INSTRUCTIONS = """\
You are connected to Arista CV-CUE (CloudVision Cognitive Unified Edge), Arista's
cloud-managed Wi-Fi platform (formerly Mojo/AirTight). APs are "managed devices";
the location hierarchy (folders → floors) scopes almost everything via location_id.

## Curated tools (common operations)
  • cvcue_session_info / cvcue_server_info — connectivity, role, version, API modules
  • cvcue_audit_log — who logged in or changed what
  • cvcue_list_locations / cvcue_get_location / cvcue_create_location / cvcue_delete_location
  • cvcue_list_aps / cvcue_get_ap / cvcue_ap_health_summary / cvcue_list_radios / cvcue_reboot_aps
  • cvcue_list_clients / cvcue_find_client / cvcue_client_health_summary
    cvcue_client_association_history / cvcue_disconnect_client — Wi-Fi clients
  • cvcue_list_ssids / cvcue_get_ssid / cvcue_ssid_usage / cvcue_delete_ssid — SSID profiles
  • cvcue_query_events / cvcue_event_summary — alerts and events
  • cvcue_list_rogue_aps / cvcue_rogue_ap_summary — WIPS (rogue / external / uncategorized APs)
  • cvcue_network_health / cvcue_client_events / cvcue_device_logs /
    cvcue_troubleshoot_client — troubleshooting
  • cvcue_application_health / cvcue_connectivity_tests — app experience, test results
  • cvcue_list_switches / cvcue_list_wired_clients — wired side

## Full REST API access (602 operations, 24 modules)
For anything else (device templates, policies, RF/radio settings, reports, packet
captures, starting client connectivity tests, users, checkpoints, ...):
  1. cvcue_api_modules  → browse modules
  2. cvcue_api_search   → find endpoints by keyword
  3. cvcue_api_schema   → parameters + request/response schema
  4. cvcue_api_execute  → call the endpoint
cvcue_api_schema also returns `caveats` (live-tested quirks) and `your_notes`. When you
prove a new quirk against the live API, save it with cvcue_save_endpoint_note.
List endpoints page with startindex (0-based offset) + pagesize. Time parameters
(fromtime/totime etc.) are epoch MILLISECONDS — even where the spec text says
microseconds, the server rejects µs values.

## Safety
Mutating calls need CVCUE_ENABLE_WRITES=true; destructive curated tools also need
confirm=true. Confirm with the user before rebooting, disconnecting or deleting.
With write guard on, a write returns status "confirm_required" with a preview and a
confirm_token instead of running: show the preview, wait for the user's explicit yes,
then repeat the identical call with confirm_token. Never confirm on the user's behalf.

## Response format
All tools return {ok, data, message}. Check ok==true before using data.
"""

HOSTED_NOTE = """
## Hosted mode
Each connection uses the caller's own CV-CUE API key. Signed-in users may have several
CV-CUE connections: cvcue_list_connections shows them and cvcue_use_connection switches
the default. Writes only work when enabled for the connection (or, with a raw key, when
the caller sent 'X-CVCUE-Enable-Writes: true') and the operator allows writes.
Secret values come back as ***REDACTED***. Write guard is on by default for signed-in
connections (and with 'X-CVCUE-Write-Guard: true' for raw keys).
"""
