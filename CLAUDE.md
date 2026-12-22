# CV-CUE MCP — working notes for Claude

MCP server for Arista CV-CUE. It runs in two places from this one codebase:

- **Local**: Claude Desktop on this Mac runs `.venv314/bin/cv-cue-mcp` (stdio), using the key in `.env`.
- **Fly.io**: `https://cv-cue-mcp.fly.dev` (hosted sign-in app + `/mcp`). claude.ai's custom connector
  (also used from Claude Code and Codex) uses it.

## Code layout (`src/cvcue_mcp/`)

Layered (DDD style); dependencies only point inwards, and `tests/test_architecture.py` enforces it.

- `domain/`: concepts and rules, no frameworks or I/O. `network/` (APs, clients, locations, events...),
  `catalog/` (API spec, caveats, notes), `safety/` (redaction, write guard), `tenancy/` (credentials, accounts).
- `application/`: one service per area, using the ports in `ports.py`. `Caller` (`caller.py`) is who a call is
  made for: gateway, write permission, write guard, notes. It's the only thing that differs between local and
  hosted. Services read with `gateway.get()`; every write is a `WriteRequest` sent by `WriteGate.send()`.
  `hosted/` holds what only the hosted app needs.
- `infrastructure/`: adapters for CV-CUE, SQLite, files and Google.
- `presentation/`: `mcp/` (thin tools, prompts, `toolkit.py`, `results.py`) and `web/` (browser routes, OAuth, middleware).

Outside the four layers: `config/` (settings from the environment) and `bootstrap/` (wires it all
together: `local.py`, `hosted.py`).

CV-CUE records stay plain dicts so unknown fields survive; domain classes wrap them.
New tool: domain rule if any → service method → thin function in `presentation/mcp/tools/`, decorated with
`@tool("Title", Effect.…)` (a new file also needs a line in `registry.py`). The title, group and effect give the
MCP annotations, the server instructions and the docs' tool reference; don't list tools anywhere else.
Tools return data, or an `Outcome` to add a message, and raise a `DomainError` subclass (`domain/errors.py`) to fail.
Only `config/` and `__main__.py` read environment variables.

## Linting

Ruff runs with every rule on. Fix the code instead of adding `noqa`; keep `noqa` for cases the code can't
avoid, with the reason. If a rule needs many exceptions, or only adds complexity without making the code
safer, disable it in `pyproject.toml` with the reason.

## How changes ship (automatic once committed)

1. Make the change, then check it: `.venv314/bin/ruff check src tests scripts` and
   `.venv314/bin/python -m pytest -q`. Both must pass before committing.
2. If tools changed, regenerate the reference: `.venv314/bin/python scripts/gen_tool_docs.py`,
   and update the docs in `docs/src/content/docs/` (and the changelog) to match.
3. Commit on `main`. The `post-commit` hook (`.githooks/`, enabled with
   `git config core.hooksPath .githooks`) then:
   - pushes to GitHub, and
   - reinstalls the local copy into `.venv314` in the background (log: `.git/post-commit-install.log`).
4. GitHub Actions (`.github/workflows/ci.yml`) runs the tests on Python 3.14, then deploys to Fly
   **only if** the `FLY_API_TOKEN` secret is set, Fly is online (at least one machine) and server files
   changed (`src/`, `Dockerfile`, `fly.toml`, `pyproject.toml`). Without the token the deploy job is skipped.
   Docs deploy to GitHub Pages via `docs.yml`, if Pages is enabled.
5. Tell the user to quit and reopen Claude Desktop to load the new local version.

Commit when a change is complete and tested, not mid-way: every commit on `main` goes live.
Never commit `.env`, `*.db`, or anything from `../cv-cue-mcp-secrets/`.

## Fly on/off

- Off (saves cost): `fly scale count 0 --app cv-cue-mcp`. The volume `cvcue_data` keeps the data.
- On with the latest code: GitHub → Actions → CI → **Run workflow**, or `fly deploy` from this folder.
  (`fly scale count 1` also works but starts the previously deployed version.)

## Gotchas

- Editable installs don't work in this folder (macOS marks `.pth` files hidden under Desktop);
  use a regular `pip install ".[http,dev]"`.
- Writes are allowed server-wide on Fly (`CVCUE_ENABLE_WRITES="true"` in `fly.toml`); each connection still opts in on the dashboard.
- `CVCUE_MASTER_KEY` encrypts stored keys; Fly can't show it again. Don't rotate it casually.
- The GitHub secret `FLY_API_TOKEN` is an app-scoped deploy token (`fly tokens list --app cv-cue-mcp`),
  expiring 2027-11-05.
