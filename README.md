# ThokDesk: a guarded WhatsApp order desk for Indian distributors

- **Workflow:** A Delhi FMCG distributor supplies hundreds of kirana shops. Today the owner and a clerk read WhatsApp texts, Hindi voice notes, photos of handwritten chits and PDF purchase orders all day, and retype them into billing software. They check udhaar and stock from memory and haggle over price on the phone. *(Volumes are being confirmed with a real Delhi distributor; the demo uses synthetic data shaped on that workflow.)*
- **Input:** Hinglish and Hindi WhatsApp texts, Hindi voice notes, chit and bill photos, and English PDF purchase orders, in four formats and three scripts (Roman Hinglish, Devanagari, English).
- **Action:** For every message the agent produces a typed, priced order draft (JSON) matched to the catalogue with a confidence score for each line. It applies credit, stock, minimum-order and price-slab rules. It answers counter-offers ("100 carton 116 lagao") from a deterministic price engine, only inside bands the owner sets. When unsure it asks instead of guessing. Every reply goes out in the buyer's language after a guard check, and nothing that commits money happens until the owner taps Approve.
- **Proof:** A frozen, labelled test set of synthetic orders. We report selective SKU-matching accuracy with SIE vs without (risk–coverage), the false-order rate with a 95% upper bound, zero offers below the price floor across adversarial negotiations, and guard false-block/false-pass rates per script. *(Numbers are added when the evaluation run is frozen; see [docs/evaluation.md](docs/evaluation.md).)*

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
        ── SIE Qwen3Guard-Gen-4B on every outgoing message (fails closed)
   ▼
read-back to the shop → shop confirms → owner approves → order confirmed
   (every step written to a hash-chained audit log)
```

Design decisions are recorded in [docs/adr](docs/adr/README.md). The most important:
- [Models never decide numbers](docs/adr/0001-models-never-decide-numbers.md).
- [A deterministic price engine](docs/adr/0003-deterministic-price-engine.md).
- [Commitment checker before guard](docs/adr/0004-commitment-checker-before-guard.md).
- [Abstain instead of guess](docs/adr/0007-abstain-instead-of-guess.md).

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

Set `THOKDESK_PROVIDER_MODE=live` with `SIE_API_KEY` and `SARVAM_API_KEY` to use the real models, and add the WhatsApp Cloud API settings to go live on WhatsApp. See [docs/setup.md](docs/setup.md).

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
| `src/thokdesk/channels` | WhatsApp Cloud API, signed buttons, web chat |
| `src/thokdesk/app` | FastAPI app, worker, pipeline, owner dashboard |
| `src/thokdesk/replenishment` | Draft purchase orders for the warehouse (extension) |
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
- a guard on every outgoing message.

ThokDesk's focus is that decision layer and measured proof that it doesn't create false orders.

## Data and licence

Every price, MRP, cost, customer, phone number and message in this repository is **synthetic**. Brand names appear only as product labels, as a distributor would use them, and imply no affiliation.

Licensed under [Apache-2.0](LICENSE).
