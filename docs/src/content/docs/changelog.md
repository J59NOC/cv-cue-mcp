---
title: What's new
description: Changes to CV-CUE MCP.
---

## December 2026

### New tool contract (breaking)

Clients that only talk to Claude need no changes. Scripts and saved prompts that call the tools do:

- `cvcue_api_execute` is replaced by `cvcue_api_read` (GET only) and `cvcue_api_write` (every other
  method), so a client can allow reads without allowing writes.
- Results have a `status` (`ok`, `confirm_required` or `error`) instead of `ok: true/false`, and are
  also sent as MCP structured content. Failures set MCP's `isError` and carry an `error.code`. See
  [Results and errors](/cv-cue-mcp/how-it-works/api-discovery/#results-and-errors).
- The write preview is directly under `data`, and its `request` has the same fields for every tool
  (`method`, `path`, and `query`, `body` and `version` when used): exactly what will be sent.
- Unknown parameters and out-of-range values (such as `page_size` over 500) are refused instead of
  being ignored or adjusted.

Also new:

- A local server in HTTP mode can require a shared token (`MCP_AUTH_TOKEN`), to run it
  [behind an MCP gateway](/cv-cue-mcp/guides/local/#behind-an-mcp-gateway).
- Every tool has a title and MCP annotations that say whether it reads, writes or destroys.
- CV-CUE's explanation of an error comes back in `error.details`, with secrets masked.
- A write whose response is too large to show is no longer reported as failed, and a write whose answer
  was lost says that it may have been carried out.
- "Writes are disabled" says how to enable them for that connection.

- CV-CUE MCP now needs Python 3.14 or later. To update a local install, recreate its virtual
  environment with Python 3.14.

### New tools and wider API coverage

- `cvcue_application_health` shows how well applications work for clients, worst first.
- `cvcue_connectivity_tests` summarises past client connectivity tests with their measurements.
- `cvcue_audit_log` shows who signed in to CV-CUE and what they changed.
- `cvcue_api_search` and `cvcue_api_schema` mark endpoints Arista has deprecated, and those that
  `cvcue_api_execute` can't fully serve.
- `cvcue_api_execute` can call endpoints that only return CSV or plain text. File uploads are refused
  with an explanation, and binary downloads are described instead of returned as garbled text.
- Client records no longer include `smartDeviceTypeName`, which Arista deprecated. Use `osType`.

### Bug fixes and API refresh

- The bundled CV-CUE API spec now matches Arista's current release: 602 operations across 24
  modules. Two operations are new (`POST /manageddevices/aps/bleminor` and the EST CA certificate
  sync), and Arista removed 13 (the Aruba and Cisco integrations and `POST /layouts/spm`).
- `cvcue_ap_health_summary` lists APs that crashed in the last 7 days among those with problems, as its
  description already said.
- More secrets are masked: WEP keys, shared keys, SNMP community strings, bearer tokens and
  webhook authorization headers used to come back in clear text. So did passphrases and sensor
  passwords overridden for a location (`/deviceconfiguration/profileoverrides`).
- `cvcue_api_execute` refuses a query string inside `path`. It used to be dropped silently, so the
  call sent could differ from the one previewed. Use `query_params`.
- Only reads are sent again after a lost answer or a server error. A repeated `PATCH` could apply twice,
  and a repeated `DELETE` reported "not found" for something it had just deleted. The error now says
  that the change may have been carried out.
- `cvcue_query_events` applies `severity` and `text` to the whole time window, not just the newest
  events, and returns `truncated` when more events may match.
- Local: a damaged notes file is left as it is and reported. Saving a note used to replace it, which lost
  every earlier note.
- Lists that span several pages are read to the end even if CV-CUE returns smaller pages than
  asked for. `cvcue_client_health_summary` says when its result is `truncated`.
- If Launchpad has no server for the customer ID you gave, you get an error. Another customer's server
  used to be picked. A Launchpad answer that isn't JSON is reported as an outage.
- `cvcue_find_client` finds clients by IPv6 address, `cvcue_troubleshoot_client` no longer reports
  "not found" when the lookup itself failed, and APs that ignored their configuration count as
  having a problem. Radios inside an AP include noise floor, band and retry rate.
- An IP address with 12 digits, such as `192.168.100.101` or `fe80::1234:5678`, is no longer taken for a
  MAC address: `cvcue_find_client` searches for the IP, and tools that need a MAC refuse it.
- Finding your server through Launchpad works when the service URL carries a customer ID, and picks
  the service that matches `CVCUE_CID`.
- Hosted: a request no longer fails when its CV-CUE session is evicted midway, and one stored key
  that can't be decrypted no longer stops the server from starting.
- Hosted: **Delete my account** no longer says the account is deleted when your session had expired and
  nothing was.
- Local HTTP: closing one MCP session no longer breaks the others, and `--host 0.0.0.0` accepts
  requests from other machines.
- Local: `--host` and `--port` also work with `MCP_TRANSPORT=http`, the project's `.env` is found when the
  server is installed in a virtual environment inside the project, and a key ID left without its value
  no longer gets in the way of a username and password.
- `.env` files with non-ASCII text load on Windows.
- Hosted: an authorization code or refresh token works once even if two requests use it at the same
  moment, and forms are refused when the browser session has no form token yet.
- If Launchpad refuses the documented spelling of the login type, the previous one is tried once.
- A write or login that CV-CUE redirects is reported as an error. It used to be followed as a GET, so a
  change that was never made could be reported as done. Reads still follow redirects.
- A CV-CUE outage during login is no longer treated as a rejected key, so the next call logs in again
  on the same client.
- The login session's ID (`sessionId` in `GET /session`) is masked. Paging and test session IDs are not.
- Hosted: each connection needs its own name. With two of the same name, `cvcue_use_connection` always
  chose the same one; for those saved earlier it now asks you to choose on the dashboard.
- Hosted: an invalid base URL is explained instead of failing with an internal error, and one with a
  query string is refused.

## November 2026

### QA fixes, round 2

- `cvcue_list_radios` returns the radios again (CV-CUE pages them under `managedWifiRadios`, which
  wasn't recognised, so the list came back empty with a non-zero total).
- `cvcue_client_health_summary` now counts only clients connected to your managed APs. Devices the
  WIPS sensors merely overhear (usually neighbours') are reported separately as
  `detected_not_connected` with a `detected_by_group` breakdown, and CV-CUE's `-5000` "no reading"
  signal value no longer lands in the "poor" bucket.
- `cvcue_list_clients` shows each client's WIPS `group` and takes a `group` filter
  (for example `AUTHORIZED`).
- `cvcue_ap_health_summary` flattens `locationId` for offline APs, like everywhere else.
- `cvcue_get_ap` no longer mistakes a 12-character AP name for a MAC address. Tools that put a MAC
  in the URL path (association history, troubleshoot, disconnect, reboot) reject anything that
  isn't a MAC, and `cvcue_reboot_aps` refuses an empty list.
- `cvcue_api_execute` rejects unknown HTTP methods and paths with `.`/`..` segments, and
  URL-encodes `path_params` values so they can't add path segments or a query string.
- When several parallel calls hit an expired CV-CUE session, the client now logs in again once
  instead of once per call (the extra logins could knock out each other's sessions).
- The consent page only says a connection can write when the server allows writes.

### QA fixes

- `cvcue_create_location` now returns the new id for locations created below a non-root parent
  (CV-CUE echoes the whole tree from the root, so the id used to come back as "not found").
- POST requests (reboot, create, disconnect...) are no longer retried after a server error or a
  dropped connection, so a slow write can't run twice. They are still retried on HTTP 429 or when
  the connection never opened.
- `cvcue_rogue_ap_summary` counts per classification now exclude managed APs, matching
  `cvcue_list_rogue_aps`.
- Documented that floors inherit their parent folder's timezone.

### Workflow prompts, confirm before write, API notes

- Six read-only [workflow prompts](/cv-cue-mcp/reference/prompts/) in Claude's + menu: RF health
  review, client deep-dive, why a client can't connect, site as-built document, rogue AP review
  and configuration audit.
- [Confirm before write](/cv-cue-mcp/guides/writes/#confirm-before-write): every write is
  previewed and runs only after your OK. On by default for new connections; switch it per
  connection on the dashboard. `X-CVCUE-Write-Guard` and `CVCUE_WRITE_GUARD` for raw keys and
  local servers.
- `cvcue_api_schema` returns live-tested [caveats](/cv-cue-mcp/how-it-works/api-discovery/#caveats-and-notes)
  and your saved notes; new `cvcue_save_endpoint_note` and `cvcue_delete_endpoint_note`.
- Stored keys now use a per-record encryption key (HKDF-SHA256 with a random salt); existing keys
  were re-encrypted automatically.
- **Disconnect all apps** on the dashboard, a rate limit on OAuth client registration, and an
  [FAQ](https://cv-cue-mcp.fly.dev/faq).

### Sign-in app and Claude custom connector

- Sign in with Google and save CV-CUE API keys as **connections**, encrypted at rest.
- Connect Claude with just the URL: OAuth 2.1 with dynamic client registration and PKCE, with
  a consent page that names the connection Claude will use.
- Several connections per account; switch from the dashboard or by asking Claude
  (`cvcue_list_connections`, `cvcue_use_connection`).
- Writes switched on per connection, under a server-wide ceiling.
- *Connected apps* on the dashboard, with one-click disconnect.
- These docs.

### Hosted endpoint

- Public bring-your-own-key endpoint at `cv-cue-mcp.fly.dev/mcp`.
- Passphrases and secrets masked in tool output; write bodies containing the mask refused.
- `cvcue_api_execute` refuses responses over 100,000 characters and shows their shape.
- `cvcue_create_location` returns the new location's ID.

### Initial release

- 30 curated tools and 4 discovery tools covering all 613 CV-CUE API operations.
