# Tasks: scheduled-demo-reset

## Task list

- [x] **T-1** Write `scripts/demo_reset.py` with `_post`, `call_reset`, and `main` (REQ-1 through REQ-5, REQ-8)
- [x] **T-2** Write `tests/scripts/__init__.py` and `tests/scripts/test_demo_reset_script.py` covering success, 401, retry on 503, retry on connection error, token-not-in-output, and default URL (REQ-1, REQ-2, REQ-3, REQ-4, REQ-5)
- [x] **T-3** Add the `thokdesk-demo-reset` cron job to `render.yaml` with region singapore, 6-hour schedule, and `DEMO_RESET_TOKEN sync: false`, and add the comment about the API service needing the same token (REQ-6, REQ-7)
- [x] **T-4** Add `THOKDESK_URL` to `.env.example` (REQ-9)
- [x] **T-5** Extend the README Deploy section to mention the cron job and `scripts/demo_reset.py` (REQ-10)
- [x] **T-6** Run `uv run pytest -q tests/scripts/` and `uv run ruff check scripts/demo_reset.py tests/scripts/`; fix any failures
