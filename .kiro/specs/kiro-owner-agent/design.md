# Design: kiro-owner-agent

## Agent (REQ-1 to REQ-4)
`.kiro/agents/thokdesk-owner.json` uses the current Kiro CLI agent format: `name`, `description`, `prompt`, `mcpServers`, `tools`, `allowedTools`, `toolsSettings`, `includeMcpJson`, `resources`. The `thokdesk` server is the one in `.kiro/settings/mcp.json`; the agent references it with `includeMcpJson: true`, so there is one definition of the server. `tools` lists `fs_read` and the six `@thokdesk/<tool>` names, so no shell, write or other MCP tool is available. `allowedTools` lists the same, so reads do not prompt. The prompt carries the rules: cite order ids, never approve, edit or send, say when data is missing. The steering file loads as a resource.

## Steering (REQ-5)
`.kiro/steering/owner-agent.md` has `inclusion: manual`. It defines the answer format, one section per question type.

## Spec check (REQ-6 to REQ-9)
`scripts/check_kiro_specs.py` exposes `check(specs_dir) -> list[str]` returning problems, and `main(argv)` which prints them and returns 1, or prints a count and returns 0. It takes an optional specs directory argument, defaulting to `.kiro/specs/`. Standard library only.

## Hook (REQ-10)
`.kiro/hooks/spec-check.json`, same shape as `checks.json`: trigger `PostFileSave`, matcher `\.kiro/specs/`, command `uv run python scripts/check_kiro_specs.py`.

## Tests and CI (REQ-11)
`tests/scripts/test_check_kiro_specs.py` builds spec folders in `tmp_path` for each outcome, plus one test on the real repository. The CI `test` job gets a step before the tests.

## Docs and judge list (REQ-12, REQ-13)
README section extended. `web/src/judge/specs.ts` gets one entry, because `tests/scripts/test_judge_specs_list.py` fails when a folder is not listed.
