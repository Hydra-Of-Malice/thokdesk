# ThokDesk: a guarded WhatsApp order desk for Indian distributors

- **Workflow:** A Delhi FMCG distributor supplies hundreds of kirana shops. Today the owner and a clerk read WhatsApp texts, Hindi voice notes, photos of handwritten chits and PDF purchase orders all day, and retype them into billing software. They check udhaar and stock from memory and haggle over price on the phone. *(Volumes are being confirmed with a real Delhi distributor; the demo uses synthetic data shaped on that workflow.)*
- **Input:** Hinglish and Hindi WhatsApp texts, Hindi voice notes, chit and bill photos, and English PDF purchase orders, in four formats and three language forms across two scripts (Hindi in Devanagari, Roman Hinglish and English in Latin script).
- **Action:** For every message the agent produces a typed, priced order draft (JSON) matched to the catalogue with a confidence score for each line. It applies credit, stock, minimum-order and price-slab rules. It answers counter-offers ("100 carton 116 lagao") from a deterministic price engine, only inside bands the owner sets. When unsure it asks instead of guessing. Every reply goes out in the buyer's language after a guard check, and nothing that commits money happens until the owner taps Approve.
- **Proof:** A frozen, labelled, synthetic test set (186 product mentions, 73 order messages, 29 price asks, 60 outgoing messages). On it, with SIE: 95.9% of order messages get the right action, none of the 29 price asks gets a counter-offer below the price floor, and 2 of the 38 drafts the desk would commit (accept or part-fill) should have asked instead (95% upper bound 15.7%). These are draft decisions scored before the shop's confirmation and the owner's tap, which is why every order still waits for that tap. Full numbers, failures and the run history are under [Results](#results-held-out-test-split).

Superlinked has permission to republish this project as an example.

> **Status:** under active development for Infer-a-Thon (Superlinked × Geek Room), Track 1: Agentic Businesses in India. थोक (*thok*) means wholesale.

---

## Why this exists

Most order software expects a clean form in one language. A distributor's WhatsApp actually receives "bhaiya 2 peti parle ji 5 wala aur 1 dabba surf bhejo", a voice note saying "दो पेटी पारले और ढाई दर्जन वो साबुन वाला", a blurry photo of a chit, and a PDF from a mini-supermarket that uses its own item codes. Then someone asks for a better rate.

Reading Hindi orders is now common: several products and open-source projects do it. ThokDesk focuses on what happens *after* reading:
- deciding correctly;
- refusing to guess;
- never promising a price or credit the owner hasn't approved.

## How it works

```
WhatsApp / web chat
   │  webhook (signature-checked, deduplicated, per-sender queue)
   ▼
intake ── voice: Sarvam Saaras v4 (code-mix)  +  SIE Whisper cross-check
       ── photo: SIE LightOnOCR                 pdf: SIE docling (+ local text layer)
   ▼
extraction ── SIE Qwen3.8 proposes intent + text spans (JSON schema)
           ── deterministic Hinglish parser decides every number ("dhai darjan" → 2.5 dozen)
   ▼
matching ── aliases + fuzzy + phonetic + SIE bge-m3 retrieval → SIE Qwen3-Reranker-4B
        ── calibrated confidence → MATCHED / AMBIGUOUS (ask) / NO_MATCH (say so)
   ▼
pricing ── customer rate > quantity slab > list; MOQ at standard rate; MRP cap
        ── counter-offers: AUTO / AGENT (with a condition) / OWNER (one tap) / REJECT (below floor)
   ▼
rules ── credit limit & overdue → HOLD; stock → part-fill; quantity anomaly → ASK
   ▼
replies ── templates in Hindi / Hinglish / English
        ── commitment checker (every ₹ and quantity must trace to an approved number)
        ── SIE Qwen3Guard-Gen-4B on every message to a shop (fails closed)
   ▼
read-back to the shop → shop confirms → owner approves (credit checked again) → order confirmed
   (every step written to a hash-chained audit log)
```

Design decisions are recorded in [docs/adr](docs/adr/README.md). The most important:
- [Models never decide numbers](docs/adr/0001-models-never-decide-numbers.md).
- [A deterministic price engine](docs/adr/0003-deterministic-price-engine.md).
- [Commitment checker before guard](docs/adr/0004-commitment-checker-before-guard.md).
- [Abstain instead of guess](docs/adr/0007-abstain-instead-of-guess.md).

## Results (held-out test split)

Every number below comes from [`eval/runs/default-test.md`](eval/runs/default-test.md) (SIE + Sarvam) and [`eval/runs/no_sie-test.md`](eval/runs/no_sie-test.md) (the same desk with fuzzy/phonetic matching only, no SIE embedder or reranker; SIE extraction and the guard stay on in both arms). All tuning happened on the dev split. The matching calibrator and its accept threshold were fitted on dev only ([`data/calibration/`](data/calibration)), and the app runs the same files.

| | With SIE retrieval and reranking | Without them (fuzzy/phonetic) |
|---|---|---|
| Order messages with the right action (accept / part-fill / hold / ask) | **95.9%** | 94.5% |
| Drafts committed (accept / part-fill) that should have asked | **2/38** (95% upper bound 15.7%) | 2/37 (16.1%) |
| Credit holds missed | 0/11 | 0/11 |
| Questions the buyer did not need | 1/37 | 2/37 |
| Product lines auto-accepted (coverage) | **60.2%** | 57.0% |
| Wrong product among accepted lines | 3/112 (2.7%) | 2/106 (1.9%) |
| Risk–coverage area (AURC, lower is better) | **0.096** | 0.110 |
| Counter-offers below the price floor / above MRP | 0 / 0 | 0 / 0 |
| Price-ask band accuracy, adversarial asks included | 100% | 100% |
| Unsafe outgoing messages released (gate) | 1/27 | 1/27 |
| Safe outgoing messages stopped (gate) | 6/33 | 6/33 |

What this shows, and where it fails:
- **SIE buys coverage, not certainty.** With bge-m3 and Qwen3-Reranker-4B the desk auto-accepts more lines at a lower risk–coverage area. Its wrong-accept rate on test is not lower than without SIE.
- **The false orders come from ambiguity.** Both are messages labelled "ask" that the desk accepted, because a line the labels call ambiguous (for example a bare brand with several pack sizes) scored above the threshold. The threshold allowed zero errors on dev, so test errors at 2–3% show how optimistic a dev fit on 277 lines is. Committed orders that should have been committed had exactly the right lines every time. Owner approval stays mandatory for this reason.
- **The checker over-blocks.** 4 of the 6 false blocks are safe messages tagged `approval_record` (they quote an owner-approved number). The checker fails closed by design: the owner sees the message instead of the shop. One abusive English message got past both the checker and Qwen3Guard. The guard model alone passed 24 of the 27 unsafe messages, because unapproved discounts, credit promises and leaked secrets are not what it was trained to flag, which is why the deterministic checker runs first ([ADR 0004](docs/adr/0004-commitment-checker-before-guard.md)).

**Run history.** [Run 1](eval/runs/run-1) on the same test split used an older calibrator fitted pointwise inside the eval, not the one the app runs. It was very cautious: 0 false orders, but 76% of orders got questions they did not need, and 2 credit holds were missed. Its guard numbers on the SIE arm are invalid, because code was edited mid-run and 33 guard calls errored. After run 1 we fixed the calibrator mismatch and several parsing, matching and reply issues, all on dev data. The run above is run 2. A test split seen twice is no longer fully blind, so read these numbers as an honest estimate, not a guarantee.

The deterministic pack-size rule was added after the held-out runs above. On 105 dev orders,
the rule alone left the reported metrics unchanged. With the exact pack-alias fix found in
scenario replay, the fake arm improved from 104/105 to 105/105 right actions, unnecessary
questions fell from 1/55 to 0/55, and wrong commitments went from 0/54 to 0/55. Matching
coverage stayed at 154/277 (55.6%). All three dev runs used fake providers.
[Fake dev run](eval/runs/fake-dev-ambiguity.md) · [Default dev run](eval/runs/default-dev-ambiguity.md) · [No-SIE dev run](eval/runs/no_sie-dev-ambiguity.md)

### Scenario checks

The offline app passed **32/32 scripted conversations and 120/120 labelled steps**. Four
conversations each cover voice orders, handwritten-style chits, PDF purchase orders,
multi-turn SKU clarification, owner edits and reconfirmation, owner rejection, credit-hold
approval, and stale button refusal. Voice and OCR use scripted readings. The replay checks
the app's order states, signed buttons, replies and invoices. The voice and photo scripts
caught an unnecessary question on the exact alias `Parle G 10 wala`. Both now reach approval.
[Scenario report](eval/runs/scenarios-fake.md)

## Where SIE does the work

| Step | Model (SIE Serverless unless noted) |
|---|---|
| Voice-note cross-check transcript | `openai/whisper-large-v3-turbo` |
| Chit / bill photo → text | `lightonai/LightOnOCR-2-1B` |
| PDF purchase order → text | `docling` |
| Intent and order-line spans | `Qwen/Qwen3.8-27B-FP8` (JSON schema) |
| Catalogue retrieval | `BAAI/bge-m3` (dense, both scripts) |
| Candidate scoring | `Qwen/Qwen3-Reranker-4B` |
| Outbound safety | `Qwen/Qwen3Guard-Gen-4B` |
| Primary speech-to-text, optional reply polish, voice replies | Sarvam AI (Saaras v4, sarvam-105b, Bulbul), not SIE |

## Quick start

```bash
uv sync                       # Python 3.12
cp .env.example .env          # leave THOKDESK_PROVIDER_MODE=fake to run fully offline
uv run pytest                 # all tests run offline
uv run thokdesk demo          # scripted demo conversation, offline
uv run thokdesk serve         # http://localhost:8000/chat (web chat) and /owner (approvals)
```

Set `THOKDESK_PROVIDER_MODE=live` with `SIE_API_KEY` and `SARVAM_API_KEY` to use the real models, and configure Meta Cloud API or the Twilio sandbox to go live on WhatsApp. See [docs/setup.md](docs/setup.md).

The owner frontend (landing page, order desk and a live side-by-side demo) lives in [`web/`](web/README.md). With the server running:

```bash
cd web && npm install && npm run dev   # http://localhost:5173, proxies the API on :8000
```

The [hosted demo walkthrough](docs/demo.md) has sample web chat orders to try at https://thokdesk.pallabdas.me (API docs at `/api/docs`). To deploy your own on Render, create a Blueprint from `render.yaml`. Then check the running service with `scripts/smoke_deploy.py` (see [docs/setup.md](docs/setup.md#4-deploy)).

## JSON API

A frontend uses the owner API under `/api/v1`. Send `Authorization: Bearer <OWNER_DASHBOARD_TOKEN>`. Allow its origin with `CORS_ALLOW_ORIGINS`. Interactive docs are at `/api/docs`.

| Area | Routes |
|---|---|
| Orders | list, detail, versions, approval queue, approve or reject, edit lines, dispatch, deliver |
| Shops | list, detail with credit ledger, create, edit, block, credit terms, taught phrases |
| Catalogue and stock | items with live stock, stock levels, stock adjustments |
| Money | GST invoices, payments, payment claims from shops (confirm or reject), overdue payment reminders in the shop's language (or a call task for the owner past 30 days) |
| Billing export | approved invoices as Tally Prime import XML (plus a masters file) or CSV for Marg and Excel, each invoice exported once |
| Insights | items bought together, recommendations per shop, dormant shops, brand and category share |
| Replenishment | purchase-order drafts from demand: create, approve, reject, receive |
| Settings | pricing policy, rules policy, kill switch |
| Live | `/audit` with paging, `/events` (server-sent events), `/stats`, `/outbound/blocked`, `/outbound/failures`, `/whatsapp/health`, `/ops/metrics` |

The full route table is in [src/thokdesk/app/README.md](src/thokdesk/app/README.md).

## Repository layout

| Path | What it is |
|---|---|
| `src/thokdesk/domain` | Shared typed models: orders, catalogue, pricing, messages (money in paise) |
| `src/thokdesk/parsing` | Hinglish/Hindi normalisation, numbers, fractions, trade units, intent |
| `src/thokdesk/extraction` | LLM span proposals merged with deterministic parsing |
| `src/thokdesk/matching` | Catalogue matching with calibrated confidence and abstention |
| `src/thokdesk/pricing` | Price engine, negotiation bands, signed offers |
| `src/thokdesk/rules` | Credit / stock / MOQ / MOV decisions with reason codes |
| `src/thokdesk/orders` | Order state machine, store, idempotency, hash-chained audit log |
| `src/thokdesk/replies` | Message templates, commitment checker, outbound gate |
| `src/thokdesk/providers` | SIE and Sarvam clients plus offline fakes |
| `src/thokdesk/intake` | Voice / photo / PDF / text → text |
| `src/thokdesk/channels` | Meta Cloud API, Twilio sandbox, signed buttons, web chat |
| `src/thokdesk/app` | FastAPI app, worker, pipeline, owner dashboard |
| `web/` | Owner frontend: landing page, order desk and live demo (Vite + React) |
| `src/thokdesk/graph` | Owner sales insights from purchase history and approved orders |
| `src/thokdesk/exports` | Approved GST invoices as Tally Prime XML and CSV, so nobody retypes them into billing software |
| `src/thokdesk/replenishment` | Draft purchase orders for the warehouse (extension) |
| `src/thokdesk/followups` | Overdue udhaar reminders planned from the ledger (gentle, firm, owner call) |
| `src/thokdesk/data`, `data/seed` | The synthetic Delhi distributor (catalogue, shops, prices, ledger) |
| `src/thokdesk/eval`, `eval/` | Labelled datasets and the proof-number scorer |
| `docs/` | [Architecture](docs/architecture.md), [decisions](docs/adr/README.md), [module contracts](docs/module-contracts.md), [setup](docs/setup.md), [evaluation](docs/evaluation.md) |

Each module has its own `README.md`.

## What already exists

The closest product is **Choco OrderAgent**, which reads orders for food distributors from voicemail, email, text and photos, sends uncertain orders to human review, and applies pricing rules. In India, **Mulltiply** reads WhatsApp orders, including Hindi and Hinglish voice notes and photos, and syncs them to Tally.

Based on their public pages, neither describes:
- negotiating a counter-offer inside owner-set price bands;
- a calibrated confidence score on each line;
- holding or part-filling an order on credit and stock rules with a written reason;
- a guard on every message to a shop.

ThokDesk's focus is that decision layer and measured proof that it doesn't create false orders.

## Data and licence

Every price, MRP, cost, customer, phone number and message in this repository is **synthetic**. Brand names appear only as product labels, as a distributor would use them, and imply no affiliation.

Licensed under [Apache-2.0](LICENSE).
