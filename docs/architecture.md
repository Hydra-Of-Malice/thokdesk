# Architecture

ThokDesk is one Python service. A FastAPI app receives WhatsApp webhooks (or web-chat posts), a per-sender worker runs each message through a synchronous pipeline, and a SQL store keeps orders, stock reservations and a hash-chained audit log. Models run outside the process: SIE Serverless and Sarvam AI, reached over HTTPS through the protocols in `thokdesk/providers/base.py`.

Each module's own `README.md` documents that module. This page shows how the modules fit together and where the safety controls sit.

## System context

```mermaid
flowchart LR
    shop["Kirana shop"] -->|WhatsApp| messaging["Meta Cloud API or Twilio Sandbox"]
    messaging <--> webhooks["ThokDesk webhooks"]
    shop -->|Demo shop chat| browser["ThokDesk web frontend"]
    owner["Distributor owner"] --> browser
    browser -->|JSON API and demo chat| service["ThokDesk FastAPI service"]
    webhooks --> service
    service <--> models["SIE Serverless and Sarvam AI"]
    service <--> sql[("SQLite or PostgreSQL")]
    service -.-> neo4j[("Optional Neo4j purchase graph")]
```

Sources include the [frontend routes](../web/src/App.tsx), [FastAPI routes](../src/thokdesk/app/main.py), [webhook handlers](../src/thokdesk/app/routes_webhook.py) and [graph documentation](../src/thokdesk/graph/README.md).

## Runtime

```mermaid
flowchart LR
    subgraph Outside
        META[Meta WhatsApp Cloud API]
        TWILIO[Twilio WhatsApp Sandbox]
        SIE[SIE Serverless]
        SARVAM[Sarvam AI]
    end
    subgraph "ThokDesk service"
        HOOK["/webhook/whatsapp or /webhook/twilio<br/>signature check, durable inbox, 200"]
        CHAT["/chat (demo web chat)"]
        OWNER["/owner dashboard"]
        W[SenderSerialWorker<br/>FIFO per sender]
        P[Pipeline]
        DB[(SQLite / Postgres<br/>orders, reservations,<br/>invoices, payments, audit chain)]
    end
    META --> HOOK --> W
    TWILIO --> HOOK
    CHAT --> W
    OWNER -->|signed synthetic tap| W
    W --> P
    P <--> DB
    P -->|STT, polish, TTS| SARVAM
    P -->|OCR, docling, extraction,<br/>retrieval, rerank, guard| SIE
    P -->|gated replies| META
    P -->|gated replies| TWILIO
```

Sources include the [runtime assembly](../src/thokdesk/app/runtime.py), [sender worker](../src/thokdesk/app/worker.py), [pipeline](../src/thokdesk/app/pipeline.py) and [order store](../src/thokdesk/orders/store.py).

- **Webhook.** Both transports verify a signature, parse the message and claim its ID in the durable
  inbox before acknowledging it. Twilio also looks up signed choices for numbered replies.
  The claim drops redeliveries.
- **Worker.** One FIFO per sender keeps a shop's messages in order ("2 peti Maggi", then "nahi, 3 kar do"). Different shops run in parallel. Taps on the same order are serialised, and the decide-and-reserve step holds a stock lock.
- **Pipeline.** Intake → extraction → matching → pricing → rules → replies → gate → send. The table in [`src/thokdesk/app/README.md`](../src/thokdesk/app/README.md) maps each step to its module.
- **Dashboard.** Approve and Reject buttons on `/owner` don't change orders directly. They queue a signed owner tap through the same path as a WhatsApp tap, so there is one code path for approval.

## WhatsApp request sequence

```mermaid
sequenceDiagram
    participant Channel as WhatsApp provider
    participant API as FastAPI webhook
    participant Store as SQL store
    participant Worker as Sender worker
    participant Desk as Order pipeline

    Channel->>API: Deliver the shop message
    API->>API: Verify signature and parse payload
    API->>Store: Claim the message in the durable inbox
    alt New message
        API-)Worker: Submit the job
        API-->>Channel: Acknowledge receipt
        Worker->>Desk: Run the job in sender order
        Desk->>Store: Read rules and record the order decision
        Desk->>Desk: Check the outgoing reply
        Desk->>Channel: Send the checked reply
        Worker->>Store: Mark inbox entry complete
    else Duplicate delivery
        API-->>Channel: Acknowledge receipt
    end
```

Sources include the [webhook handlers](../src/thokdesk/app/routes_webhook.py), [worker](../src/thokdesk/app/worker.py), [pipeline](../src/thokdesk/app/pipeline.py) and [outbound sender](../src/thokdesk/app/outbox.py).

## Trust boundaries

| Comes from | Trusted? | How it is handled |
|---|---|---|
| Message text, captions, forwarded chits | No | Treated as data. Extraction flags instruction-like text ("boss ne approve kiya", "ignore previous") as `INJECTION_SUSPECTED`, and that text can't change the intent. |
| Voice transcripts, OCR text, PDF text | No | Two voice readings are compared. Disagreement on a number or product becomes a question to the shop. |
| LLM output (extraction, reply polish) | No | The extraction schema has no number fields. Spans must appear in the message, and the parser re-reads every quantity and price from them. Polished replies pass the commitment checker and the guard. |
| Button payloads | Only if signed | HMAC over order id, version, action and nonce. A tap on an older order version gets a "stale button" notice. |
| Price offers | Only if signed | HMAC bound to the price-list version and an expiry. Unsigned or expired offers can't be quoted. |
| Owner settings: price book, floor, bands, credit limits | Yes | Seed data supplies the defaults. The authenticated JSON API saves policy and credit overrides and audits each change. The cost floor is never written into any reply. |

## How a false order is prevented

No single control is relied on. An order is confirmed only when all of these pass.

| Risk | Control | Module |
|---|---|---|
| Wrong product | Calibrated match confidence, with abstention: AMBIGUOUS asks with options, NO_MATCH says so | `matching` |
| Wrong quantity | The deterministic Hinglish parser decides numbers; the LLM can't. A quantity far above the shop's history is asked about. | `parsing`, `extraction`, `rules` |
| Misheard voice note | Two transcripts (Sarvam Saaras, SIE Whisper); any disagreement becomes a question | `intake`, `extraction` |
| Forwarded or repeated order | Content fingerprint and perceptual image hash, with a 30-minute window; "naya order hai?" | `orders` |
| Promising an unapproved price | Deterministic price engine with bands AUTO / AGENT / OWNER / REJECT; signed offers | `pricing` |
| Order beyond credit or stock | Credit limit and overdue → HOLD for the owner, checked at the draft and again at approval; short stock → part-fill with the shortfall stated | `rules` |
| Reply that commits to anything unapproved | Commitment checker: every ₹, quantity and product in the text must trace to a quote or a signed offer | `replies` |
| Unsafe or off-topic reply | Qwen3Guard-Gen-4B on every message to a shop (internal owner notes skip it); fails closed | `replies`, `providers` |
| Anything else going wrong | Shop read-back, then owner approval. Kill switch ("BOT BAND") stops all customer messages. | `app`, `orders` |

## Privacy at the agent boundary

Before any tool result leaves the read-only MCP server (`thokdesk/mcp_server.py`) for an outside agent such as Kiro, `thokdesk/privacy/redact.py` masks personal data. Fixed patterns always run and replace Indian mobile numbers and 12-digit WhatsApp ids with `[PHONE]`, UPI ids with `[UPI]` and emails with `[EMAIL]`, so numbers are masked even when no model is reachable. Superlinked's `superlinked/pii-redact` model on SIE then finds names and places (`[PERSON]`, `[ADDRESS]`) in free-text fields such as messages, what the shop wrote and shop names; it is used only when `SIE_API_KEY` is set and sees text that the patterns have already masked. Order, SKU and customer ids, amounts and dates are left unchanged so the agent can still reason about the desk. If the model call fails, the failure is logged and the pattern masking still applies. The owner console and the owner API are not affected and still show the original text; `MCP_REDACT=false` turns masking off for the MCP server only.

## Order lifecycle

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> NEEDS_CLARIFICATION: question
    RECEIVED --> AWAITING_CUSTOMER_CONFIRMATION: read-back sent
    RECEIVED --> HELD: credit / overdue
    NEEDS_CLARIFICATION --> NEEDS_CLARIFICATION: another question
    NEEDS_CLARIFICATION --> AWAITING_CUSTOMER_CONFIRMATION: answered
    AWAITING_CUSTOMER_CONFIRMATION --> AWAITING_OWNER_APPROVAL: shop taps "Haan"
    AWAITING_CUSTOMER_CONFIRMATION --> AWAITING_CUSTOMER_CONFIRMATION: shop changes order
    AWAITING_OWNER_APPROVAL --> APPROVED: owner approves (OWNER_APPROVED)
    AWAITING_OWNER_APPROVAL --> AWAITING_CUSTOMER_CONFIRMATION: owner edits
    AWAITING_OWNER_APPROVAL --> HELD: credit recheck at approval fails
    HELD --> AWAITING_OWNER_APPROVAL: owner overrides
    APPROVED --> CANCELLED: before dispatch
    AWAITING_OWNER_APPROVAL --> REJECTED
    APPROVED --> DISPATCHED: owner records dispatch
    DISPATCHED --> DELIVERED: owner records delivery
    DELIVERED --> [*]
    REJECTED --> [*]
    CANCELLED --> [*]
    EXPIRED --> [*]
```

Cancel and expiry edges from the open states are left out of the diagram for readability. `orders.state_machine.TRANSITIONS` is the full table. `APPROVED` can only be reached from `AWAITING_OWNER_APPROVAL`, with the reason `OWNER_APPROVED`. Every transition bumps the order version and writes an audit entry.

Credit is checked twice: when the draft is decided, and again inside the approval transaction against the shop's balance at that moment, with the same rules code. Two pending orders from one shop can each pass against the same headroom at draft time. Once the first is approved and invoiced, approving the second fails the recheck: it moves to `HELD` with the credit reason, is not invoiced, and an `approval_credit_recheck_failed` audit entry records the before and after figures. The owner lifts it like any credit hold, and the later approval is audited as `approval_credit_override_used`.

## Fulfilment and customer ledger

Approval freezes the fulfilled lines and issues an invoice in the same transaction. The invoice counts against the shop's credit as soon as the owner commits the order. Its issue date is the configured business date and its due date adds the shop's credit days. Startup imports opening invoices and backfills previously approved orders once, using the business date of the upgrade for the backfilled invoices.

Quotes include GST. Seed prices are derived from MRP, and pricing compares quotes and signed offers directly with the MRP ceiling. Invoice tax is backed out of each filled line's gross total using the SKU's GST rate. The tax is rounded half-up to a paisa. For Delhi shops (GST state code 07), CGST gets half rounded down and SGST gets the remainder. Other shops receive IGST. The taxable value plus the tax components equals the quoted gross on every line.

Dispatch consumes the order's reservation by decrementing both on-hand and reserved pieces in the transaction that advances the order and writes the audit entry. Delivery advances the order without changing stock. Both shop notifications go through the same outbound gate as the approval confirmation. The cancellation edge closes at dispatch. Cancelling an approved order releases its reservation, voids the invoice and puts any allocated receipts back on account.

Owner-recorded receipts pay open invoices oldest issue date first, then time of approval and invoice ID. Surplus remains on account and applies when invoices are issued. A shop's payment message creates a pending claim. Owner confirmation records and allocates a verified receipt atomically with the claim decision. The credit rules read the store's current unpaid balances, including opening invoices.

## When a model is down

Every provider failure reaches the pipeline as a `ProviderError`. The rule is to fall back to something weaker but still safe, or to ask. A failure never becomes a guess.

- No embedder or reranker: matching runs fuzzy and phonetic only, with the same abstention threshold. The `no_sie` evaluation arm measures exactly this.
- No extraction LLM: the deterministic rule extractor's result is used.
- One voice transcript missing: the order goes ahead on the single reading, with a note.
- OCR unreadable: the shop is asked to type the order or send a clearer photo.
- Guard unreachable or unparseable: the reply is not sent. The shop gets a neutral "team will reply" notice and the owner is told.

[`src/thokdesk/providers/README.md`](../src/thokdesk/providers/README.md) has the full slot-by-slot table, the retry policy and the cold-start notes.

## Data

- Money is integer paise everywhere. `pricing.format_inr` is the only formatter.
- Quantities resolve to whole pieces, using each SKU's pieces per case, inner and strip.
- The world (catalogue, shops, price book, stock, invoices, purchase history) is synthetic and generated deterministically by `thokdesk.data`. Brand names are product labels only.

```mermaid
erDiagram
    orders ||--|{ order_versions : records
    orders ||--o{ stock_reservations : reserves
    stock ||--o{ stock_reservations : allocates
    orders o|--o| invoices : generates
    orders o|--o{ audit_log : traces
    invoices ||--o{ payment_allocations : receives
    payments ||--o{ payment_allocations : funds
```

This diagram shows logical links for the order, stock and ledger. The database declares foreign keys for invoice orders and payment allocations. The store tracks order history, reservations and audit entries by their IDs.

Sources include the [table definitions](../src/thokdesk/orders/tables.py) and [order store](../src/thokdesk/orders/store.py).

## Deployment

```mermaid
flowchart LR
    browser["Browser"] -->|HTTPS| site["Render static site · React build"]
    site -->|API and chat rewrites| api["Render Docker web service · FastAPI"]
    browser -.->|Live event stream| api
    messaging["Meta Cloud API or Twilio Sandbox"] <-->|Webhooks and replies| api
    api <--> db[("Render PostgreSQL")]
    api <--> models["SIE Serverless and Sarvam AI"]
```

The public domain serves the static frontend and rewrites backend requests. The frontend connects directly to the API service for server-sent events. See [Render deployment](setup.md#4-deploy) and the [web package deployment notes](../web/README.md#build-and-deploy).

Sources include the [Render Blueprint](../render.yaml), [Dockerfile](../Dockerfile) and [frontend API client](../web/src/lib/api.ts).

## Known limitations

- The webhook keeps each message in a durable inbox (`orders.Store.enqueue_inbound`) before it acknowledges the WhatsApp provider, and a restarted process replays what it did not finish. Delivery is at least once: a message that crashed half-way through the pipeline runs again, and the duplicate-order fingerprint catches a repeated order. A message that fails three times is parked as `failed` and shown in `/ops/metrics`.
- One dashboard password; no per-user accounts.
- WhatsApp approval cards require an owner message in the past 24 hours. A configured [approval notification template](setup.md#owner-approval-notification-template) alerts the owner to review the order in the dashboard when that window is closed.
- Intent detection is keyword-based. The LLM proposes text spans but can't override CANCEL, PAYMENT_CLAIM or PRICE_ASK found by the rules.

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
