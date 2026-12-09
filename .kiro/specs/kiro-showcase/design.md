# Design: kiro-showcase

## Manifest (REQ-1 to REQ-5)
`scripts/kiro_manifest.py` (stdlib only) builds one dict and writes it with `json.dumps(sort_keys=True, indent=2)`. Specs come from `.kiro/specs/*` in name order. Title is the first `#` heading with a leading "Requirements:" removed; intro is the first non-heading paragraph, trimmed to 300 characters at a word boundary. Requirements are `- **REQ-n** text` bullets, or `### Requirement n: title` headings (id and title); the title is the text up to the first comma or "SHALL". Files are backticked tokens in `design.md` and `tasks.md` that look like paths and exist in the repository. Steering front matter is parsed by hand (`inclusion`, `fileMatchPattern`). Hooks, agent and MCP come from JSON; MCP `env` keeps names only. Tool names and docstrings come from `ast` over `mcp_server.py`, for the functions named in `READ_ONLY_TOOLS`.
`--check` rebuilds in memory and compares with the file. `tests/scripts/test_kiro_manifest.py` runs the check and a few shape tests.

## Backend (REQ-6 to REQ-11)
`mcp_server.py` moves the six tool bodies to module-level functions taking `get` (a callable that does one GET), for example `get_order(get, order_id)`. `build_server` registers thin wrappers with the same names, signatures and docstrings, so the MCP tool list is unchanged. A `TOOL_FUNCTIONS` mapping and `describe_tools()` (name, description, parameters from `inspect`) serve the playground.
`app/routes_kiro.py` has a router with the `require_owner` dependency. It builds an `httpx.Client` for `http://127.0.0.1:{PORT}` with the Bearer token from settings (or none), unless `app.state.kiro_http` is set (tests). Handlers are sync, so the loopback call does not block the event loop. The result goes through `redact_json` with the SIE finder only in live mode. A per-IP sliding window of 20 calls a minute guards POST; results over 60,000 characters become `{truncated, characters, preview}`.

## Page (REQ-12 to REQ-19)
`web/src/kiro/Kiro.tsx` imports `manifest.json` (Vite JSON import) and `kiro.css`. Sections: hero counts, flow, specs, steering and hooks, playground, agent. `useTool` is a react-query mutation calling `api.post`. Argument defaults come from `/api/v1/queue` (first order id and its `customer_id`), falling back to `/api/v1/orders?limit=1`. GitHub links are built from `REPO + /blob/main/ + path`.

## Wiring (REQ-5, REQ-20)
`App.tsx` gets a lazy `/kiro` route. Links go in `Landing.tsx`, `Judge.tsx` and `README.md`. The hook `.kiro/hooks/spec-check.json` also regenerates the manifest on save; CI gets a `--check` step. `render.yaml` already rewrites `/*` to `/index.html`, so no change is needed.

## Tests
`tests/app/test_kiro_tools.py` (list, run `list_waiting_orders` and `low_stock`, unknown 404, masking, missing argument, rate limit) and `tests/scripts/test_kiro_manifest.py`.
