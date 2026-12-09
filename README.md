# ThokDesk

**Workflow:** The order desk of an Indian FMCG distributor. Today the owner and a clerk read every WhatsApp order and retype it into billing software, checking credit and stock from memory.<br>
**Input:** WhatsApp messages from kirana shops: Hinglish and Hindi text, Hindi voice notes, photos of handwritten chits and English PDF purchase orders.<br>
**Action:** A typed, priced order draft from the distributor's own rate card, with a credit and stock decision and its reason, a read-back in the shop's language, and, after the owner's tap, a booked order with a GST invoice and a Tally export.<br>
**Proof:** A frozen held-out test set: right action on 95.9% of 73 order messages, no counter-offer below the price floor across 29 price asks, 0 of 11 credit holds missed, with the misses published next to the wins in [the evaluation report](docs/evaluation.md).

**Judges with 90 seconds:** start at [the judge quickstart](https://thokdesk.pallabdas.me/judge) for the WhatsApp number, a QR code and five steps. **With more time:** the [judge guide](JUDGING.md) maps each scoring area to a command, a file and the expected result, and `scripts/verify.sh` runs every CI check from a clean checkout.

**Team ThokDesk**

- Aditya Arnav
- Pallab Das
- Sriram

Live link: [thokdesk.pallabdas.me](https://thokdesk.pallabdas.me/)

<p align="center">
  <img src="docs/images/hero.png" width="760"
       alt="ThokDesk landing page inviting visitors to order on WhatsApp as a buyer and decide as the seller, with the demo number, a QR code and four steps">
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
| Repeat order and order status | Repeats a shop's last approved order at today's prices after fresh stock and credit checks, and answers "mera order kahan hai" from the stored order status. |
| Shop confirmation and owner approval | Sends a read-back in the buyer's language, checks every outgoing commitment, and records changes in an audit log. |
| Billing and collections | Creates GST invoices, supports Tally XML and CSV exports, and tracks payments, claims and overdue reminders. |
| Owner console | Shows approval and fulfilment queues, available and reserved stock, sales insights, and draft purchase orders for restocking, for all shops or one picked in the header. |
| Buyer and seller demo | Anyone can order as a buyer from one of five demo shops on WhatsApp, then approve or reject as the seller on `/seller` or in the WhatsApp seller menu. |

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

### Where SIE does the work

Superlinked's SIE Serverless runs nine of the models. Each one reads, finds or checks. None of them sets a quantity, a price or a credit decision ([ADR 0001](docs/adr/0001-models-never-decide-numbers.md)). The model ids are the defaults in [`src/thokdesk/config.py`](src/thokdesk/config.py), called through [`src/thokdesk/providers/sie.py`](src/thokdesk/providers/sie.py).

| Step | SIE model | What it may and may not do |
| --- | --- | --- |
| Voice-note cross-check | `openai/whisper-large-v3-turbo` | Gives a second transcript. If it disagrees with Sarvam Saaras on a number or product, the shop is asked. It never picks the winner. |
| Chit or bill photo to text | `lightonai/LightOnOCR-2-1B` | Turns the photo into text. Unreadable output becomes a request for a clearer photo. |
| PDF purchase order to text | `docling` | Turns the PDF into text. The parser reads every quantity from that text. |
| Short-reply router | `knowledgator/gliclass-instruct-large-v1.0` | Reads the intent of short replies. When it and the rules agree that a message is a confirmation, greeting or payment with no order lines, the 27B call below is skipped. It never decides an order: in a live run, 0 of 261 orders and price asks skipped the 27B model ([router run](eval/runs/intent-router.md)). |
| Intent and order-line spans | `Qwen/Qwen3.8-27B-FP8` | Proposes text spans through a JSON schema with no number fields. Spans must appear in the message. |
| Catalogue retrieval | `BAAI/bge-m3` | Finds candidate packs in Devanagari and Roman script. |
| Candidate scoring | `Qwen/Qwen3-Reranker-4B` | Scores candidates. A calibrator fitted on dev data turns the score into a confidence. Below the threshold, the desk asks. |
| Outbound safety | `Qwen/Qwen3Guard-Gen-4B` | Checks every message to a shop after the deterministic commitment checker. If it fails or cannot be reached, the reply is not sent. |
| Privacy at the agent boundary | `superlinked/pii-redact` | Masks names and places in every result the MCP server gives an outside AI agent such as Kiro. Phone numbers, WhatsApp ids, UPI ids and emails are always masked by pattern as well, so they stay hidden when the model is down. |

Sarvam AI provides the primary Hindi transcript (Saaras v4), optional reply polish (sarvam-105b) and voice synthesis (Bulbul). The [evaluation](docs/evaluation.md) compares the desk with and without SIE retrieval and reranking.

Every SIE response states the credits it charged. The desk adds them up per order, and `/api/v1/stats` reports the median SIE credits per order and the credits per model; the live figures are on [/brief](https://thokdesk.pallabdas.me/brief). On a local live run, one two-line order cost 43 credits over 6 calls, 29 of them for the 27B extraction model. The short-reply router answers a confirmation for 1 credit instead of 9.

## Screenshots

These 1440 × 900 desktop captures were taken from the live site in Chrome with reduced motion turned on. Every shop, order and price in them is synthetic demo data.

<p align="center">
  <img src="docs/images/demo.png" width="860"
       alt="Live demo with a shop's WhatsApp-style chat and sample orders on the left and the owner's desk of priced order drafts on the right">
  <br><em>Try a sample message as a shop and follow its draft on the owner's desk.</em>
</p>

<table>
  <tr>
    <td width="50%"><img src="docs/images/approvals.png"
         alt="Approvals queue under the All shops picker, with original messages, line confidence scores, totals, hold reasons and approval controls"></td>
    <td width="50%"><img src="docs/images/stock.png"
         alt="Stock screen with product pack sizes, MRP, free stock, reserved stock and low-stock filters"></td>
  </tr>
  <tr>
    <td><em>The owner reviews each draft before approving it. The shop picker in the header narrows the console to one storefront.</em></td>
    <td><em>Stock shows what is free to sell and what is already reserved.</em></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/buyer.png"
         alt="Buyer page explaining how to pick a shop, send a list on WhatsApp and check the read-back, in five steps"></td>
    <td width="50%"><img src="docs/images/seller.png"
         alt="Seller page where the distributor approves or rejects the orders buyers confirmed on WhatsApp"></td>
  </tr>
  <tr>
    <td><em>A buyer picks one of five demo shops and orders on WhatsApp.</em></td>
    <td><em>The seller decides those orders here or on WhatsApp, and the buyer hears back.</em></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/images/judge.png"
         alt="Judge quickstart with the WhatsApp demo number, a QR code and five steps with the reply to expect"></td>
    <td width="50%"><img src="docs/images/kiro.png"
         alt="Built with Kiro page with counts of specs, requirement lines, tasks, steering files, hooks and MCP tools, and how the team works with Kiro"></td>
  </tr>
  <tr>
    <td><em>The judge quickstart: scan, say hi, and follow five steps.</em></td>
    <td><em>The /kiro page reads the specs, steering, hooks and agent from <code>.kiro/</code>.</em></td>
  </tr>
</table>

## Results (held-out test split)

With SIE retrieval and reranking, ThokDesk picked the correct action for **95.9%** of 73 held-out order messages. None of the 29 price asks produced an offer below the price floor. The desk recommended accepting or part-filling **2 of 38 drafts** that should have gone back to the buyer for clarification. These decisions were scored before shop confirmation and owner approval.

The [evaluation report](docs/evaluation.md#results-held-out-test-split) covers all 186 product mentions, 73 order messages, 29 price asks and 60 outgoing messages, including the fuzzy/phonetic comparison and failures. The [offline scenario replay](eval/runs/scenarios-fake.md) passed **32/32 conversations** and **120/120 labelled steps** using scripted voice and OCR readings.

## Brief checklist

Each line of the Track 1 brief, and where to check it. Demo links open the live site with synthetic shops. The same map, with live links, is at [/brief](https://thokdesk.pallabdas.me/brief), and the demo's [five-case panel](https://thokdesk.pallabdas.me/demo#brief-run) sends all five cases and shows what came back.

| The agent must | How ThokDesk does it | Check it |
| --- | --- | --- |
| Use SIE | Nine SIE models read voice, photos and PDFs, route short replies, propose spans, retrieve, rerank, guard and mask personal data | [Where SIE does the work](#where-sie-does-the-work), [`providers/sie.py`](src/thokdesk/providers/sie.py) |
| Read at least three input formats and two languages | Text, voice notes, chit photos and PDF orders, in Hindi, Hinglish and English | [`intake/convert.py`](src/thokdesk/intake/convert.py), [scenario replay](eval/runs/scenarios-fake.md), [Hindi demo](https://thokdesk.pallabdas.me/demo?scenario=hindi) |
| Pull out structured records | Typed order lines with SKU ids, quantities in units, prices in integer paise and timestamps | [`domain/orders.py`](src/thokdesk/domain/orders.py), [`parsing/`](src/thokdesk/parsing) |
| Match messy names, show confidence, say so when there is no match | Calibrated confidence on every line; below the threshold the desk asks the shop instead of picking | [`matching/matcher.py`](src/thokdesk/matching/matcher.py), [ADR 0007](docs/adr/0007-abstain-instead-of-guess.md), [unsure demo](https://thokdesk.pallabdas.me/demo?scenario=unsure) |
| Decide with the rules and history, and explain why | Credit, overdue, stock, minimum-order and usual-quantity rules, each decision with a written reason | [`rules/engine.py`](src/thokdesk/rules/engine.py), [`rules/explain.py`](src/thokdesk/rules/explain.py), [odd-quantity demo](https://thokdesk.pallabdas.me/demo?scenario=odd) |
| Reply in the sender's language; guard every message; money waits for a person | Replies in Hindi, Hinglish or English; commitment checker then Qwen3Guard on every shop message; the owner's tap books the order and rechecks credit | [`intake/language.py`](src/thokdesk/intake/language.py), [`tests/replies/test_gate.py`](tests/replies/test_gate.py), [`tests/app/test_approval_credit_recheck.py`](tests/app/test_approval_credit_recheck.py), [ADR 0004](docs/adr/0004-commitment-checker-before-guard.md) |
| Produce structured JSON with the messages | Every order is stored as JSON at `/orders/{id}.json`; every message sent is in the hash-chained audit log | [`app/routes_owner.py`](src/thokdesk/app/routes_owner.py), [`orders/audit.py`](src/thokdesk/orders/audit.py) |

| The demo must show | Where | Check it |
| --- | --- | --- |
| Five cases across three input formats and two languages | One click sends a Hindi text, a chit photo, a PDF order, an unclear pack and an overdue shop; 32 more conversations are replayed offline (voice and OCR readings scripted) | [five-case panel](https://thokdesk.pallabdas.me/demo#brief-run), [scenario replay](eval/runs/scenarios-fake.md) |
| One messy reference matched correctly | A PDF order naming items by the shop's own codes and short descriptions ("FB-10101 \| PG GLUCO BISC 65G") matched to packs, with confidence | [PDF demo](https://thokdesk.pallabdas.me/demo?scenario=pdf), [Hinglish demo](https://thokdesk.pallabdas.me/demo?scenario=hinglish) |
| One unclear case where the agent asks | "do peti mari lite" has several packs, so the desk asks which one | [unsure demo](https://thokdesk.pallabdas.me/demo?scenario=unsure), [`tests/app/test_clarify.py`](tests/app/test_clarify.py) |
| One case held back because of a rule | An overdue shop's order is held on credit and lands on the owner's desk | [overdue demo](https://thokdesk.pallabdas.me/demo?scenario=overdue) |
| The final output and messages | Read-back, owner approval, confirmation, GST invoice, and the stored order as JSON beside the messages sent for it | [five-case panel](https://thokdesk.pallabdas.me/demo#brief-run), [`tests/app/test_hosted_demo.py`](tests/app/test_hosted_demo.py), [demo walkthrough](docs/demo.md) |

## Closest products

The closest product we found is **Choco OrderAgent**, which reads food-distributor orders from voicemail, email, text and photos, sends uncertain ones to human review and applies pricing rules. In India, **Mulltiply** reads WhatsApp orders, including Hindi and Hinglish voice notes and photos, and syncs them to Tally. Based on their public pages, neither describes four things ThokDesk does: negotiating a counter-offer inside owner-set price bands, a calibrated confidence score on each line, holding or part-filling an order on credit and stock rules with a written reason, and a guard on every message to a shop. More in [related products](docs/related-products.md).

## Tech stack

| Component | Purpose | License |
| --- | --- | --- |
| FastAPI and Uvicorn | Serve webhooks, demo chat and the owner API | MIT and BSD-3-Clause |
| React 19, TypeScript and Vite | Landing page, demo and owner console | MIT, Apache-2.0 and MIT |
| SQLAlchemy, SQLite and PostgreSQL | Persist orders, versions, invoices, stock and the audit log | MIT, public domain and PostgreSQL License |
| fpdf2 | The GST invoice PDF sent after approval | LGPL-3.0-only |
| segno | The UPI QR code on the invoice PDF | BSD-3-Clause |
| MCP Python SDK | The read-only MCP server (`thokdesk mcp`) | MIT |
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

Run them all with one command: `scripts/verify.sh` (`SKIP_DOCKER=1` skips the image check). Or one at a time:

```bash
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run pytest
uv run python scripts/run_scenarios.py && git diff --exit-code eval/runs/scenarios-fake.md
npm --prefix web run lint
npm --prefix web test
npm --prefix web run build
docker build -t thokdesk . && docker run --rm --env-file .env.example -p 8000:8000 thokdesk
```

[GitHub Actions](.github/workflows/ci.yml) runs these checks, runs the store and app tests against PostgreSQL 16, regenerates the published scenario replay and fails if it differs from the committed report, and builds the Docker image and checks its `/health`.

### Deploy

Create a Render Blueprint from [render.yaml](render.yaml) for the static frontend, Docker API service and PostgreSQL database. See [setup and deployment](docs/setup.md#4-deploy) for provider keys, WhatsApp transports and the smoke test. The live API describes its routes at `/api/docs`.

`render.yaml` also includes a `thokdesk-demo-reset` cron job that runs `scripts/demo_reset.py` every six hours to restore the shared demo to seed stock and close stale open orders. Set `DEMO_RESET_TOKEN` on **both** the `thokdesk` API service and the `thokdesk-demo-reset` cron job in the Render dashboard (the same value for both). The script reads `THOKDESK_URL` (defaults to `https://thokdesk.onrender.com`) and can also be run locally:

```bash
THOKDESK_URL=http://localhost:8000 DEMO_RESET_TOKEN=... python scripts/demo_reset.py
```

## Working on ThokDesk with Kiro

The repository is configured for [Kiro](https://kiro.dev) (the files are in [`.kiro/`](.kiro)). See it live at [`/kiro`](https://thokdesk.pallabdas.me/kiro): the specs, steering, hooks and agent from these files, and a playground that runs the six MCP tools against the demo desk.

- **Steering** gives Kiro the product rules ([`product.md`](.kiro/steering/product.md)), the stack and the five checks ([`tech.md`](.kiro/steering/tech.md)) and the repository map ([`structure.md`](.kiro/steering/structure.md)) on every request. [`order-rules.md`](.kiro/steering/order-rules.md) is added only when a file in `pricing`, `rules`, `replies` or `orders` is open, and states the four rules that code must keep: models never decide numbers, unsure means ask, no promise without a record, and the owner taps last.
- **Hooks** ([`checks.json`](.kiro/hooks/checks.json)) run `ruff` when a Python file is saved, `oxlint` when a file under `web/src` is saved, and the offline app tests when the agent stops. They are shell commands, so they cost no credits.
- **MCP** ([`mcp.json`](.kiro/settings/mcp.json)) starts `thokdesk mcp`, a read-only MCP server over the owner API. Set `THOKDESK_API_URL` and `OWNER_DASHBOARD_TOKEN` and Kiro can answer six questions about a running desk: what waits for approval (`list_waiting_orders`), one order's full record (`get_order`), why the desk decided what it did, line by line with confidence (`explain_decision`), a shop's khata (`shop_khata`), what is low on stock (`low_stock`) and which replies the gate stopped and why (`blocked_replies`). No tool approves, rejects, edits or sends: the owner's tap stays the last step. Personal data is masked before any result leaves the desk; with `SIE_API_KEY` set, the SIE PII model masks names and places too.

```bash
uv sync --extra mcp
THOKDESK_API_URL=http://localhost:8000 uv run thokdesk mcp   # stdio; Kiro starts it from mcp.json
```

### Owner agent

[`.kiro/agents/thokdesk-owner.json`](.kiro/agents/thokdesk-owner.json) is a Kiro custom agent for the distributor. It has the six read-only MCP tools and file reading, and nothing else. Start it with the same environment as the MCP server:

```bash
THOKDESK_API_URL=http://localhost:8000 OWNER_DASHBOARD_TOKEN=... kiro-cli chat --agent thokdesk-owner
```

It answers questions about waiting orders, why the desk decided or asked what it did, a shop's khata, low stock and replies the gate blocked. It cites the order id of every order it mentions, says when a value is missing instead of estimating it, and declines to approve, edit or send: only the owner's tap does that. The answer format is in [`owner-agent.md`](.kiro/steering/owner-agent.md), a manual steering file.

### Spec check hook

[`spec-check.json`](.kiro/hooks/spec-check.json) runs `scripts/check_kiro_specs.py` when a file under `.kiro/specs/` is saved, and CI runs it too. It fails if a spec folder lacks `requirements.md`, `design.md` or `tasks.md`, if `requirements.md` has no "SHALL", or if `tasks.md` has an unticked `- [ ]` task.

```bash
uv run python scripts/check_kiro_specs.py
```

`scripts/kiro_manifest.py` writes `web/src/kiro/manifest.json` from `.kiro/` (the `/kiro` page reads it). A second hook in `spec-check.json` regenerates it when a Kiro file is saved, and CI runs `uv run python scripts/kiro_manifest.py --check`, which fails when the committed file is stale.

Ten features were built with Kiro CLI through Kiro specs. Kiro wrote each spec (requirements in EARS form, design, task list) and then the code and tests; the changes were reviewed before merging:

| Spec | What it added |
|---|---|
| [`demo-voice-sample`](.kiro/specs/demo-voice-sample) | The Hindi voice note sample on `/demo`, with an offline fallback in `scripts/make_demo_samples.py` |
| [`scheduled-demo-reset`](.kiro/specs/scheduled-demo-reset) | `scripts/demo_reset.py` and the `thokdesk-demo-reset` Render cron job |
| [`cost-per-order-estimate`](.kiro/specs/cost-per-order-estimate) | The `MODEL_PRICES` setting and the cost-per-order estimate in `/api/v1/stats` |
| [`kiro-owner-agent`](.kiro/specs/kiro-owner-agent) | The `thokdesk-owner` agent, its steering file and the spec check hook |
| [`judge-quickstart`](.kiro/specs/judge-quickstart) | The `/judge` page: the WhatsApp number, a QR code and five steps with the reply to expect |
| [`live-proof-strip`](.kiro/specs/live-proof-strip) | The "Live now" strip on the landing page, from `/health` and `/api/v1/stats`, and `last_order_at` |
| [`public-status-page`](.kiro/specs/public-status-page) | The public `/status` page: service checks, model timings and orders per day |
| [`pii-redaction-for-agents`](.kiro/specs/pii-redaction-for-agents) | `src/thokdesk/privacy/`: personal data masked in every MCP tool result, with `superlinked/pii-redact` and patterns |
| [`kiro-showcase`](.kiro/specs/kiro-showcase) | The `/kiro` page, `scripts/kiro_manifest.py` (generates `web/src/kiro/manifest.json` from `.kiro/`) and `/api/v1/kiro/tools`, which runs the six MCP tools from the website |
| [`shop-picker`](.kiro/specs/shop-picker) | A shop picker in the console header, on `/seller` and in the WhatsApp seller menu, and a `storefront` filter on the orders, queue, stats, stock, catalogue and seller endpoints |

## Repository map

| Path | What it holds |
| --- | --- |
| `src/thokdesk/domain` | Shared typed models for orders, pricing, messages and the catalogue, with money in paise |
| `src/thokdesk/parsing` and `extraction` | Hindi and Hinglish normalisation, numbers and units, with model-proposed text spans |
| `src/thokdesk/intake` and `channels` | Voice, image, PDF and text intake plus Meta, Twilio, web chat and signed buttons |
| `src/thokdesk/matching`, `pricing` and `rules` | Catalogue confidence, price bands, signed offers, credit and stock decisions |
| `src/thokdesk/orders` and `replies` | Order state, idempotency, audit chain, templates, commitment and reply checks |
| `src/thokdesk/app` and `providers` | FastAPI routes, worker, pipeline, owner dashboard, guest WhatsApp demo, live clients and offline fakes |
| `src/thokdesk/mcp_server.py` and `.kiro/` | Read-only MCP server over the owner API, and the Kiro steering, hooks and MCP settings |
| `src/thokdesk/graph`, `exports`, `replenishment` and `followups` | Sales insights, invoice exports, warehouse purchase drafts and overdue reminders |
| `web/` | [Landing page, side-by-side demo and owner console](web/README.md) |
| `data/seed` and `src/thokdesk/data` | Synthetic catalogue, shops, prices, stock and ledger |
| `eval/` and `src/thokdesk/eval` | Labelled datasets, saved runs and scoring |
| `docs/` | [Setup, architecture, operations and evaluation guides](docs/README.md) |
| `JUDGING.md` and `scripts/verify.sh` | Judging areas mapped to evidence, and every CI check in one command |

## Documentation

- [Judge guide](JUDGING.md) maps each scoring area to a command, a file and the expected result.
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
