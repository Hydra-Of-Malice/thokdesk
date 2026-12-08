---
inclusion: always
---

# Repository structure

| Path | What it holds |
| --- | --- |
| `src/thokdesk/domain` | Shared typed models for orders, pricing, messages and the catalogue, with money in paise |
| `src/thokdesk/parsing` and `extraction` | Hindi and Hinglish normalisation, numbers and units, with model-proposed text spans |
| `src/thokdesk/intake` and `channels` | Voice, image, PDF and text intake plus Meta, Twilio, web chat and signed buttons |
| `src/thokdesk/matching`, `pricing` and `rules` | Catalogue confidence, price bands, signed offers, credit and stock decisions |
| `src/thokdesk/orders` and `replies` | Order state, idempotency, audit chain, templates, commitment and reply checks |
| `src/thokdesk/app` and `providers` | FastAPI routes, worker, pipeline, owner dashboard, guest demo, live clients and offline fakes |
| `src/thokdesk/graph`, `exports`, `replenishment` and `followups` | Sales insights, invoice exports, warehouse purchase drafts and overdue reminders |
| `src/thokdesk/mcp_server.py` | Read-only MCP server over the owner API |
| `web/` | Landing page, side-by-side demo, `/brief` page and owner console |
| `data/seed` | Synthetic catalogue, shops, prices, stock and ledger |
| `eval/` | Labelled datasets, saved runs and scoring |
| `docs/` | Setup, architecture, operations, evaluation and ADRs |
| `tests/` | One folder per package; app tests in `tests/app` |

The pipeline order is fixed in `docs/module-contracts.md`: claim and dedupe, sender tier, button taps, intake, extraction, duplicate fingerprint, matching, rules and price engine, negotiation, replies, outbound gate, store and audit, send.
