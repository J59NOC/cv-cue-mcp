---
title: Curated tools and API discovery
description: Why CV-CUE MCP exposes 42 tools instead of 602, and how Claude finds and calls any CV-CUE endpoint.
---

The CV-CUE REST API has **602 operations across 24 modules**. Exposing one MCP tool per
operation would swamp the model: the tool list alone would fill much of the context window, and
no model can pick reliably from hundreds of similar names.

CV-CUE MCP splits the work in two.

## Curated tools for everyday questions

33 tools cover what people ask most: APs, clients, SSIDs, locations, events, WIPS and
troubleshooting. They do more than pass through one API call:

- **Rollups.** `cvcue_ap_health_summary` pages through every AP and returns counts by model,
  firmware and status, plus the offline and problem APs, instead of hundreds of raw records.
- **One-shot troubleshooting.** `cvcue_troubleshoot_client` combines the client record,
  association history, connection logs, failure events and CV-CUE's inferences in one call.
- **Cleaned-up output.** Location IDs are flattened from `{"type":"locallocationid","id":5}` to
  `5`, timestamps become ISO-8601, and empty fields are dropped.
- **Safety.** Write tools check that writes are enabled, go through
  [confirm before write](/cv-cue-mcp/guides/writes/#confirm-before-write) when it's on, and
  destructive ones also require `confirm=true`.

## Five API tools for everything else

For device templates, policies, RF settings, reports, packet captures and the rest, Claude uses
the API the way you would with the docs open:

| Step | Tool | What it does |
|---|---|---|
| 1 | `cvcue_api_modules` | Lists the 24 modules with operation counts |
| 2 | `cvcue_api_search` | Finds endpoints by keyword, optionally by module and HTTP method |
| 3 | `cvcue_api_schema` | Shows an endpoint's parameters, request body and response schema |
| 4 | `cvcue_api_read` | Calls a GET endpoint with your connection |
| 4 | `cvcue_api_write` ✎ | Calls any other endpoint with your connection |

Steps 1–3 read a copy of Arista's published OpenAPI spec bundled with the server, so they're
instant and don't touch your CV-CUE account. Only step 4 calls the API.

### Caveats and notes

The spec doesn't always match how the live API behaves. `cvcue_api_schema` therefore returns two
extra lists with every endpoint:

- **`caveats`**: quirks verified against a live CV-CUE server and shipped with CV-CUE MCP. For
  example, time parameters are epoch milliseconds even where the spec says microseconds; device
  templates need `modelspecific=false` to stay a manageable size; and `startindex` is a record
  offset, not a page number.
- **`your_notes`**: quirks Claude found and saved for your account with
  `cvcue_save_endpoint_note`. They're private to you, come back on every later lookup of that
  endpoint, and can be removed with `cvcue_delete_endpoint_note`.

Claude is told to save only facts it proved against the live API, never guesses, secrets or
customer data. Notes are limited to 500 characters, 10 per endpoint and 300 per account. Notes
need an account; with a raw API key there's nowhere to keep them. On a local server they're kept
in `~/.cvcue-mcp/notes.json`.

### Guard rails

- `cvcue_api_read` can't send anything but a GET, so a client can allow it without allowing writes.
- `cvcue_api_write` is refused unless writes are enabled for the connection, and is
  previewed for your OK first when confirm before write is on.
- Write bodies that contain the `***REDACTED***` placeholder are refused, so a read-modify-write
  can't overwrite a real passphrase with the mask.
- Reads that return over 100,000 characters are refused with a preview of their shape and tips to
  narrow the request (`fields=[…]`, paging, `locationid`, `modelspecific=false`). A write that
  returns that much is reported as done, with the shape.

- Endpoints that take a file upload (imports, certificates, licences, floor-plan images) aren't
  supported and are refused before anything is sent. Binary downloads such as backups are described
  by type and size instead of shown. CSV and plain-text responses come back as text.

`cvcue_api_search` and `cvcue_api_schema` mark these with `limitation`, and endpoints Arista is
retiring with `deprecated`.

## Results and errors

Every tool returns an object with a `status`, both as MCP structured content and as JSON text:

```json
{ "status": "ok", "data": { … }, "message": "…" }
{ "status": "confirm_required", "message": "…", "data": { "action": "…", "target": "…", "request": { … }, "confirm_token": "…" } }
{ "status": "error", "message": "No managed AP matches 'lobby-3'", "error": { "code": "not_found" } }
```

`message` is left out when there's nothing to add. Errors also set MCP's `isError`, and `error.code`
says what kind of problem it is:

| Code | Meaning |
|---|---|
| `invalid_request` | The input breaks a rule; the message says which |
| `not_found` | No such AP, client, location, endpoint or note |
| `writes_disabled` | Writes are off; the message says how to turn them on |
| `not_connected`, `account_required` | No CV-CUE connection, or the tool needs a signed-in user |
| `response_too_large` | Narrow the request; `error.details.shape` shows what came back |
| `auth_failed` | CV-CUE or Launchpad rejected the key |
| `upstream_error` | CV-CUE refused the request: see `error.http_status` and `error.details` |
| `upstream_unavailable` | CV-CUE couldn't be reached or didn't answer |
| `internal_error` | A bug in CV-CUE MCP |

Arguments that don't fit a tool's schema, including unknown ones, are refused by the MCP library with
`isError` and a plain-text message.
