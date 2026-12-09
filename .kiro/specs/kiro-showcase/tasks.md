# Tasks: kiro-showcase

- [x] **T-1** Read steering, `mcp_server.py`, `security.py`, the landing and judge CSS (REQ-21)
- [x] **T-2** Refactor `mcp_server.py` into plain tool functions plus thin MCP wrappers (REQ-7)
- [x] **T-3** Write `src/thokdesk/app/routes_kiro.py` and register it in `main.py` (REQ-6 to REQ-11)
- [x] **T-4** Write `tests/app/test_kiro_tools.py` (REQ-6 to REQ-11)
- [x] **T-5** Write `scripts/kiro_manifest.py` with `--check` (REQ-1 to REQ-4)
- [x] **T-6** Write `tests/scripts/test_kiro_manifest.py` (REQ-4)
- [x] **T-7** Add the manifest check to the hook and to CI (REQ-5)
- [x] **T-8** Write `web/src/kiro/Kiro.tsx` and `kiro.css` and the `/kiro` route in `App.tsx` (REQ-12 to REQ-19)
- [x] **T-9** Add links in `Landing.tsx`, `Judge.tsx` and `README.md`, and the spec in `specs.ts` and the README table (REQ-20)
- [x] **T-10** Confirm `render.yaml` serves `/kiro` through `/*` to `/index.html` (REQ-20)
- [x] **T-11** Regenerate the manifest, then run pytest, ruff, `npm run build` and `npm run lint` (REQ-3, REQ-21)
