# Requirements: kiro-showcase

A public `/kiro` page, "Built with Kiro", that shows judges where and how the project uses Kiro, with links to the real files, and lets them run the six read-only MCP tools live.

Terms: **manifest** is `web/src/kiro/manifest.json`, generated from `.kiro/` and `src/thokdesk/mcp_server.py` by `scripts/kiro_manifest.py`. **Playground** is `GET /api/v1/kiro/tools` and `POST /api/v1/kiro/tools/{name}`. **The page** is `Kiro.tsx` in `web/src/kiro/`. **Tool** is one of the six functions in `READ_ONLY_TOOLS`.

- **REQ-1** WHEN `scripts/kiro_manifest.py` runs, THE SYSTEM SHALL write the manifest with, for each spec, its slug, title, intro, requirements, EARS line count, task checkboxes and the repository files named in its design and tasks.
- **REQ-2** WHEN the script runs, THE SYSTEM SHALL also record each steering file with its inclusion mode, each hook with its trigger and action, the custom agent, the MCP servers with environment variable names only, and the MCP tool names with the first paragraph of their docstrings parsed with `ast`.
- **REQ-3** THE SYSTEM SHALL write the manifest deterministically (sorted keys, stable order) and SHALL NOT write any environment variable value, token or secret.
- **REQ-4** WHEN `scripts/kiro_manifest.py --check` runs and the committed manifest differs from a fresh one, THE SYSTEM SHALL exit 1 and name the command that regenerates it.
- **REQ-5** WHEN a file under `.kiro/` or `src/thokdesk/mcp_server.py` is saved, THE SYSTEM SHALL regenerate the manifest through a Kiro hook, and WHEN CI runs, THE SYSTEM SHALL run `scripts/kiro_manifest.py --check`.
- **REQ-6** WHEN a client calls `GET /api/v1/kiro/tools`, THE SYSTEM SHALL list the six tools with their description and parameters.
- **REQ-7** WHEN a client calls `POST /api/v1/kiro/tools/{name}` with a known name and its arguments, THE SYSTEM SHALL run the same function body the MCP server runs and return the result masked with `redact_json`.
- **REQ-8** IF the tool name is unknown, THEN THE SYSTEM SHALL answer 404. IF a required argument is missing, THEN THE SYSTEM SHALL answer 422. IF the desk has no such record, THEN THE SYSTEM SHALL answer 404 with the reason.
- **REQ-9** WHEN one client sends more than 20 playground calls in a minute, THE SYSTEM SHALL answer 429 with `Retry-After`.
- **REQ-10** WHEN a result is larger than the size cap, THE SYSTEM SHALL return a truncated flag and a text preview instead of the full result.
- **REQ-11** THE SYSTEM SHALL apply the same owner authentication as the other `/api/v1` routes, SHALL NOT return the dashboard token, and SHALL expose no tool that writes.
- **REQ-12** WHEN a visitor opens `/kiro`, THE SYSTEM SHALL render a hero with counts of specs, EARS lines, tasks done and total, steering files, hooks and MCP tools, all computed from the manifest.
- **REQ-13** THE SYSTEM SHALL show the four-step flow (steering, spec, implementation, hooks and CI), each step linking to a real file on GitHub.
- **REQ-14** WHEN a visitor presses a spec row, THE SYSTEM SHALL expand it (a button with `aria-expanded`) to show its intro, requirements, task checklist with done marks and file links, and SHALL show tasks done of total on the row.
- **REQ-15** THE SYSTEM SHALL show steering files and hooks as cards with their inclusion mode or trigger.
- **REQ-16** WHEN a visitor presses a tool button, THE SYSTEM SHALL call the playground, show the JSON result in a scrollable block with the call latency, and note that names and numbers are masked as Kiro sees them.
- **REQ-17** WHERE a tool needs an argument, THE SYSTEM SHALL prefill it from the live queue or latest order when one exists, and SHALL otherwise leave it empty and say why.
- **REQ-18** IF a playground call or a prefill request fails, THEN THE SYSTEM SHALL show the status and message as returned.
- **REQ-19** THE SYSTEM SHALL show the custom agent's tools and the `kiro-cli` command from `README.md` in a copyable block.
- **REQ-20** THE SYSTEM SHALL link `/kiro` from the landing header, from `/judge` and from `README.md`, and SHALL list the spec in the README table and in `web/src/judge/specs.ts`.
- **REQ-21** THE SYSTEM SHALL invent no count, date or claim, add no dependency, reuse existing design tokens, and keep the word "password" out of anything the backend sends to WhatsApp.
