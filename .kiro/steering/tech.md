---
inclusion: always
---

# Tech stack and commands

- Backend: Python 3.12, FastAPI, SQLAlchemy (SQLite locally, PostgreSQL on Render), pydantic-settings, pytest, ruff. Package and runner: `uv`. Source in `src/thokdesk`.
- Frontend: React 19, TypeScript, Vite, React Router, TanStack Query, GSAP and Lenis, oxlint. Source in `web/`. Hand-written CSS with tokens in `web/src/styles/base.css`; no component framework.
- Models: SIE Serverless (Whisper large v3 turbo, LightOnOCR-2-1B, docling, Qwen3.8-27B extraction, GLiClass intent router, bge-m3, Qwen3-Reranker-4B, Qwen3Guard-Gen-4B, superlinked/pii-redact) and Sarvam AI (Saaras, sarvam-105b, Bulbul), behind the protocols in `src/thokdesk/providers/base.py`.
- Channels: Meta WhatsApp Cloud API or the Twilio sandbox, plus a web chat for the demo.
- Money is integer paise everywhere.
- Every SIE response reports the credits it charged; `providers/credits.py` tallies them per metered call, and `/api/v1/stats` reports SIE credits per order. Do not invent a cost figure.

## Commands

```bash
uv sync                      # install
uv run thokdesk serve        # API, worker, web chat on :8000 (fake providers by default)
npm --prefix web run dev     # frontend on :5173, proxied to :8000
uv run thokdesk demo         # scripted offline conversation
uv run thokdesk mcp          # read-only MCP server over the owner API (needs --extra mcp)
```

## The five checks (all must pass before a pull request)

```bash
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run pytest
npm --prefix web run lint
npm --prefix web run build
```

Tests run offline with fake providers (`THOKDESK_PROVIDER_MODE=fake`). Never call SIE, Sarvam or WhatsApp from a test.

Commits follow Conventional Commits (`feat(web): ...`, `fix: ...`, `docs: ...`).
