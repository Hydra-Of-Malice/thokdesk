# ThokDesk

**Team ThokDesk**

- Aditya Arnav
- Pallab Das
- Sriram

Live link: [thokdesk.pallabdas.me](https://thokdesk.pallabdas.me/)

<p align="center">
  <img src="docs/images/hero.png" width="760"
       alt="ThokDesk landing page with four WhatsApp order inputs and an example priced order draft">
</p>

ThokDesk is a WhatsApp order desk for Indian distributors. Kirana shops can send Hindi or Hinglish texts, Hindi voice notes, photos of handwritten order slips, or English PDF purchase orders. The desk turns them into priced drafts, checks credit and stock, and asks about unclear items. The shop confirms the draft and the distributor approves it before the desk books an order.

The repository contains the order service, a browser demo, an owner console, and a synthetic Delhi FMCG dataset for repeatable tests. We built it for **Infer-a-Thon** (Superlinked × Geek Room), **Track 1: Agentic Businesses in India**. थोक (*thok*) means wholesale. Superlinked has permission to republish this project as an example.

## Features

| Feature | What it does |
| --- | --- |
| Order intake | Reads text, voice notes, order-slip photos and purchase-order PDFs across Hindi, Hinglish and English. |
| Catalogue matching | Matches items to specific packs, shows a confidence score per line, and asks the buyer when a pack or quantity is unclear. |
| Pricing and negotiation | Applies customer rates, quantity slabs and owner-set bands to quote prices and handle counter-offers. |
| Credit and stock checks | Holds orders when credit rules require it and offers a partial fill when only some stock is available. |
| Shop confirmation and owner approval | Sends a read-back in the buyer's language, checks every outgoing commitment, and records changes in an audit log. |
| Billing and collections | Creates GST invoices, supports Tally XML and CSV exports, and tracks payments, claims and overdue reminders. |
| Owner console | Shows approval and fulfilment queues, available and reserved stock, sales insights, and draft purchase orders for restocking. |

## How it works

WhatsApp and demo messages enter the same order pipeline, while the owner console uses the FastAPI owner API.

```mermaid
flowchart TB
    shop["Kirana shop · WhatsApp or web chat"]
    owner["Distributor · Owner console"]
    transport["Meta Cloud API or Twilio Sandbox"]
    subgraph desk["ThokDesk · FastAPI"]
        intake["Webhook or web chat"]
        worker["Per-sender worker"]
        pipeline["Read, match, price and check"]
        gate["Commitment checker and reply guard"]
        approval["Owner approval and credit recheck"]
    end
    models["SIE Serverless and Sarvam AI"]
    db[("SQLite or PostgreSQL")]

    shop -->|WhatsApp| transport --> intake
    shop -->|Demo| intake
    intake -.-> worker --> pipeline --> gate
    pipeline <-->|Readings and matches| models
    pipeline --> db
    gate -->|Read-back or clarification| shop
    pipeline -->|Shop confirms draft| approval
    owner --> approval --> db
    approval -->|Order confirmation| gate
```

Model output helps with transcription, reading documents and finding products. The parser and price engine determine quantities and prices, and the order rules decide whether to ask, hold or offer a partial fill. The reply gate checks outgoing messages, while the approval transaction rechecks credit and records the order and invoice. See the [architecture notes](docs/architecture.md) for the data model, request sequence and deployment.

## Screenshots

These 1440 × 900 desktop captures show the demo and console with synthetic shop data.

<p align="center">
  <img src="docs/images/demo.png" width="860"
       alt="Side-by-side live demo with a shop's WhatsApp-style chat and the owner's priced order drafts">
  <br><em>Try a sample message as a shop and follow its draft on the owner's desk.</em>
</p>

<table>
  <tr>
    <td width="50%"><img src="docs/images/approvals.png"
         alt="Approvals queue with original messages, line confidence scores, totals and approval controls"></td>
    <td width="50%"><img src="docs/images/stock.png"
         alt="Stock screen with product pack sizes, free stock, reserved stock and low-stock filters"></td>
  </tr>
  <tr>
    <td><em>The owner reviews each draft before approving it.</em></td>
    <td><em>Stock shows what is free to sell and what is already reserved.</em></td>
  </tr>
</table>

## Results (held-out test split)

With SIE retrieval and reranking, ThokDesk picked the correct action for **95.9%** of 73 held-out order messages. None of the 29 price asks produced an offer below the price floor. The desk recommended accepting or part-filling **2 of 38 drafts** that should have gone back to the buyer for clarification. These decisions were scored before shop confirmation and owner approval.

The [evaluation report](docs/evaluation.md#results-held-out-test-split) covers all 186 product mentions, 73 order messages, 29 price asks and 60 outgoing messages, including the fuzzy/phonetic comparison and failures. The [offline scenario replay](eval/runs/scenarios-fake.md) passed **32/32 conversations** and **120/120 labelled steps** using scripted voice and OCR readings.

## Tech stack

| Component | Purpose | License |
| --- | --- | --- |
| FastAPI and Uvicorn | Serve webhooks, demo chat and the owner API | MIT and BSD-3-Clause |
| React 19, TypeScript and Vite | Landing page, demo and owner console | MIT, Apache-2.0 and MIT |
| SQLAlchemy, SQLite and PostgreSQL | Persist orders, versions, invoices, stock and the audit log | MIT, public domain and PostgreSQL License |
| SIE Serverless and Sarvam AI | Hosted transcription, extraction, matching and reply checks | Provider terms for the hosted services |
| Meta WhatsApp Cloud API and Twilio Sandbox | WhatsApp webhooks, media and replies | Provider terms for the hosted services |

## Quick start

For the backend, install Python 3.12 and `uv`. For the React frontend, use Node.js 24, the version used in CI.

```bash
git clone https://github.com/Hydra-Of-Malice/thokdesk.git
cd thokdesk
uv sync
cp .env.example .env
uv run thokdesk demo
uv run thokdesk serve
```

The example environment uses fake providers and synthetic data. Open <http://localhost:8000/chat> for web chat or <http://localhost:8000/owner> for the server-rendered dashboard. For the React console and side-by-side demo, leave the backend running and start the frontend in another terminal at <http://localhost:5173>.

```bash
cd web
npm ci
npm run dev
```

### Checks

```bash
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run pytest
npm --prefix web run lint
npm --prefix web run build
```

[GitHub Actions](.github/workflows/ci.yml) runs these checks and runs the store and app tests against PostgreSQL 16.

### Deploy

Create a Render Blueprint from [render.yaml](render.yaml) for the static frontend, Docker API service and PostgreSQL database. See [setup and deployment](docs/setup.md#4-deploy) for provider keys, WhatsApp transports and the smoke test. The live API describes its routes at `/api/docs`.

## Repository map

| Path | What it holds |
| --- | --- |
| `src/thokdesk/domain` | Shared typed models for orders, pricing, messages and the catalogue, with money in paise |
| `src/thokdesk/parsing` and `extraction` | Hindi and Hinglish normalisation, numbers and units, with model-proposed text spans |
| `src/thokdesk/intake` and `channels` | Voice, image, PDF and text intake plus Meta, Twilio, web chat and signed buttons |
| `src/thokdesk/matching`, `pricing` and `rules` | Catalogue confidence, price bands, signed offers, credit and stock decisions |
| `src/thokdesk/orders` and `replies` | Order state, idempotency, audit chain, templates, commitment and reply checks |
| `src/thokdesk/app` and `providers` | FastAPI routes, worker, pipeline, owner dashboard, live clients and offline fakes |
| `src/thokdesk/graph`, `exports`, `replenishment` and `followups` | Sales insights, invoice exports, warehouse purchase drafts and overdue reminders |
| `web/` | [Landing page, side-by-side demo and owner console](web/README.md) |
| `data/seed` and `src/thokdesk/data` | Synthetic catalogue, shops, prices, stock and ledger |
| `eval/` and `src/thokdesk/eval` | Labelled datasets, saved runs and scoring |
| `docs/` | [Setup, architecture, operations and evaluation guides](docs/README.md) |

## Documentation

- [Architecture](docs/architecture.md) covers runtime components, the order lifecycle, trust boundaries and model responsibilities.
- [Configuration](docs/CONFIGURATION.md) lists the settings for offline, demo and live environments.
- [Setup and deployment](docs/setup.md) covers the real models, WhatsApp and Render.
- [User guide](docs/user-guide.md) and [hosted demo walkthrough](docs/demo.md) explain the screens and include sample messages.
- [Owner API](docs/api/README.md) and [module contracts](docs/module-contracts.md) describe the interfaces.
- [Evaluation](docs/evaluation.md) records the held-out metrics, replay results and run history.
- [Troubleshooting](docs/TROUBLESHOOTING.md) covers common setup and integration failures.
- [Architecture decisions](docs/adr/README.md) and [related products](docs/related-products.md) explain the project context.

## Known limits

- The test data, shop records, prices and phone numbers are synthetic. Brand names are catalogue labels and imply no affiliation. The Delhi distributor's order volumes remain unconfirmed.
- Ambiguous product lines can still clear the match threshold and produce an incorrect draft. Shop confirmation and owner approval remain part of the flow.
- The outbound checker blocked 6 of 33 safe replies on the held-out set. One of 27 unsafe replies passed both checks.
- The owner console uses a shared credential. WhatsApp approval cards also depend on the provider's messaging window. A configured Meta template can prompt the owner to open the dashboard when that window closes.

## License

ThokDesk is licensed under [Apache-2.0](LICENSE). See the [third-party notices](THIRD_PARTY_NOTICES.md) for the web fonts and libraries.
