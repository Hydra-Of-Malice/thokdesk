# Tasks: kiro-owner-agent

- [x] **T-1** Read steering, `checks.json`, `mcp.json`, CI and README; check the agent format with `kiro-cli agent` (REQ-1)
- [x] **T-2** Write `scripts/check_kiro_specs.py` (REQ-6, REQ-7, REQ-8, REQ-9)
- [x] **T-3** Write `tests/scripts/test_check_kiro_specs.py` (REQ-11)
- [x] **T-4** Write `.kiro/hooks/spec-check.json` (REQ-10)
- [x] **T-5** Add the spec-check step to `.github/workflows/ci.yml` (REQ-11)
- [x] **T-6** Write `.kiro/agents/thokdesk-owner.json` and validate it with `kiro-cli agent validate` (REQ-1, REQ-2, REQ-3, REQ-4)
- [x] **T-7** Write `.kiro/steering/owner-agent.md` (REQ-5)
- [x] **T-8** Extend the README section and add the spec to `web/src/judge/specs.ts` (REQ-12, REQ-13)
- [x] **T-9** Run `uv run pytest -q`, `uv run ruff check src tests`, `npm run build`, `npm run lint`; fix failures (REQ-11)
