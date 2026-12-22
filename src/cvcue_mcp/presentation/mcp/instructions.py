"""Server instructions shown to the model. The list of tools comes from the tools themselves."""

from __future__ import annotations

from .toolkit import Toolbox

_INTRO = """\
You are connected to Arista CV-CUE (CloudVision Cognitive Unified Edge), Arista's
cloud-managed Wi-Fi platform (formerly Mojo/AirTight). APs are "managed devices";
the location hierarchy (folders → floors) scopes almost everything via location_id.

## Tools
"""

_GUIDE = """
## Full REST API access
For anything without its own tool (device templates, policies, RF/radio settings, reports,
packet captures, starting client connectivity tests, users, checkpoints, ...):
  1. cvcue_api_modules  → browse modules
  2. cvcue_api_search   → find endpoints by keyword
  3. cvcue_api_schema   → parameters + request/response schema
  4. cvcue_api_read     → GET it, or cvcue_api_write for any other method
cvcue_api_schema also returns `caveats` (live-tested quirks) and `your_notes`. When you
prove a new quirk against the live API, save it with cvcue_save_endpoint_note.
List endpoints page with startindex (0-based offset) + pagesize. Time parameters
(fromtime/totime etc.) are epoch MILLISECONDS — even where the spec text says
microseconds, the server rejects µs values.

## Safety
Tools that change the network only work when writes are enabled for the connection;
destructive curated tools also need confirm=true. Confirm with the user before rebooting,
disconnecting or deleting. With write guard on, a write returns status "confirm_required"
with a preview and a confirm_token instead of running: show the preview, wait for the user's
explicit yes, then repeat the identical call with confirm_token. Never confirm on the user's
behalf. Secret values come back as ***REDACTED***.

## Results
Every result has a `status`: "ok" (use `data`), "confirm_required" (nothing was sent yet) or
"error" (`message` says what went wrong, `error.code` what kind of problem it is, and
`error.details` holds CV-CUE's own explanation when there is one). Arguments that don't fit a
tool's schema are refused with a plain-text error instead; nothing was sent.
"""


def render_instructions(toolbox: Toolbox) -> str:
    lines = [f"  • {group}: {', '.join(spec.name for spec in specs)}" for group, specs in toolbox.by_group().items()]
    return _INTRO + "\n".join(lines) + "\n" + _GUIDE


HOSTED_NOTE = """
## Hosted mode
Each connection uses the caller's own CV-CUE API key. Signed-in users may have several
CV-CUE connections: cvcue_list_connections shows them and cvcue_use_connection switches
the default. Writes only work when enabled for the connection (or, with a raw key, when
the caller sent 'X-CVCUE-Enable-Writes: true') and the operator allows writes. Write guard
is on by default for signed-in connections (and with 'X-CVCUE-Write-Guard: true' for raw keys).
"""
