# `thokdesk.app`: web app, worker, pipeline and owner dashboard

`create_app()` builds the FastAPI app: the WhatsApp webhook, a per-sender background worker, the pipeline that wires every module together, the owner dashboard and the demo web chat. `thokdesk serve` runs it (see `thokdesk/cli.py`).

## Request flow

```mermaid
flowchart TD
    WA[WhatsApp Cloud API] -->|POST /webhook/whatsapp| SIG{X-Hub-Signature-256 valid?}
    SIG -->|no| R403[403]
    SIG -->|yes| PARSE[channels.parse_webhook]
    PARSE --> CLAIM{store.claim_message wamid}
    CLAIM -->|already seen| ACK[200 at once]
    CLAIM -->|new| Q[SenderSerialWorker: FIFO per sender]
    Q --> ACK
    WEB[Demo web chat: POST /chat/sender] --> Q
    DASH[Dashboard Approve / Reject: signed token] -->|synthetic owner tap| Q
    Q -->|thread pool| RT[Runtime.process: mark read, download media]
    RT --> P[Pipeline.handle]

    P --> TIER{sender}
    TIER -->|blocked| SILENT[no reply]
    TIER -->|unknown| ENQ[enquiry-only notice]
    TIER -->|owner| OWN[owner taps / BOT BAND / status]
    TIER -->|shop, button| BTN[verify HMAC, order, who, version, then act]
    TIER -->|shop, message| IN[intake.to_text]
    IN --> EX[extraction.extract, both voice readings, compare_readings]
    EX --> DUP[content / image fingerprint]
    DUP --> M[matching.Matcher.match per line]
    M --> RU[rules.decide with pricing.PriceEngine, then orders.transition, reserve stock]
    RU --> NEG[pricing.evaluate_ask for price asks]
    NEG --> RE[replies.render / render_owner_card]
    RE --> GATE{replies.OutboundGate: kill switch, commitments, guard}
    GATE -->|released| SAVE[store.save_order + audit] --> SEND[Outbox: WhatsApp or web chat]
    GATE -->|held| HOLD[neutral notice to shop + note to owner; audited]
```

Both WhatsApp transports acknowledge each message after verifying the signature and storing it in
the durable inbox. Twilio also resolves numbered replies to signed choices before enqueueing.
The worker runs the pipeline and sends any replies after the webhook returns.

## Routes

| Method | Path | Auth | Purpose |
|---|---|---|---|
| GET | `/webhook/whatsapp` | `hub.verify_token` | Meta's subscription handshake; echoes `hub.challenge` |
| POST | `/webhook/whatsapp` | `X-Hub-Signature-256` | checks the signature (403 if bad), parses, claims each `wamid`, queues, returns 200 |
| POST | `/webhook/twilio` | `X-Twilio-Signature` | checks the form signature, claims each Message SID, queues, returns empty TwiML |
| POST | `/webhook/twilio/status` | `X-Twilio-Signature` | records failed and undelivered messages for the owner |
| GET | `/chat` | owner | demo web chat page, labelled "Demo web chat (fallback for WhatsApp)" |
| POST | `/chat/{sender}` | owner | text, voice note, photo, PDF (10 MB max) or a button tap, as `sender` |
| GET | `/chat/{sender}/messages?after=` | owner | transcript entries after a sequence number (the page polls this) |
| GET | `/owner` | owner | approval queue (awaiting approval, credit holds, price requests), blocked replies, recent orders, kill switch |
| GET | `/owner/orders/{id}` | owner | one order: lines, confidences, reasons, negotiation, JSON and audit trail |
| POST | `/owner/orders/{id}/approve` | owner + signed token | approve the order, or an owner-band price request |
| POST | `/owner/orders/{id}/reject` | owner + signed token | reject the order, or decline a price request |
| POST | `/owner/kill-switch` | owner + signed token | stop or resume every customer-facing message |
| GET | `/orders/{id}.json` | owner | the stored order as JSON |
| GET | `/api/v1/meta` | owner | distributor, business date, mode, enum values, categories, areas |
| GET | `/api/v1/orders?status=&customer_id=&limit=&offset=` | owner | order list (status may be a comma list), with total for paging |
| GET | `/api/v1/orders/{id}` | owner | stored order JSON, display view with signed action tokens, audit trail |
| GET | `/api/v1/orders/{id}/versions` | owner | every saved version of the order |
| GET | `/api/v1/customers?q=&area=&overdue_only=` | owner | shops with outstanding, overdue and credit limit |
| GET | `/api/v1/customers/{id}` | owner | profile, ledger with open invoices and headroom, usual items, recent orders |
| GET | `/api/v1/catalogue?q=&category=&brand=&in_stock=` | owner | SKUs with live stock |
| GET | `/api/v1/catalogue/{sku_id}` | owner | one SKU with list prices, slabs and MOQ (never cost or floor) |
| GET | `/api/v1/stock?low_only=` | owner | on-hand, reserved and available pieces per SKU |
| GET | `/api/v1/queue` | owner | orders waiting for the owner (approval, credit hold, price request) with open decisions |
| POST | `/api/v1/orders/{id}/decision` | owner | JSON `{decision: approve\|reject, version, target?: order\|price}`; queued as a signed owner tap; 409 on a stale version |
| POST | `/api/v1/orders/{id}/edit` | owner | JSON `{version, changes: [{line_no, sku_id?, unit?, qty?, remove?}], add: [{sku_id, unit, qty}], note?}`; re-decided, shop gets a new read-back; 409 when stale |
| POST | `/api/v1/kill-switch` | owner | JSON `{on: bool}`; stop or resume customer messages |
| GET | `/api/v1/outbound/blocked?limit=` | owner | outgoing messages the gate stopped, with reasons |
| GET | `/api/v1/outbound/failures?limit=&after=` | owner | persisted WhatsApp delivery failures, newest first, with a hashed recipient and troubleshooting hints |
| GET | `/api/v1/whatsapp/health` | owner | Meta Graph sending health and WABA webhook subscription |
| GET | `/api/v1/stats?days=` | owner | KPIs: orders by status, approved and waiting value, line coverage, negotiation bands, input/language mix, top SKUs and shops, per-day series |
| GET | `/api/v1/audit?after=&limit=&event=&order_id=` | owner | audit entries after a cursor (polling) |
| GET | `/api/v1/events?after=&timeout=` | owner | server-sent events: each new audit entry as `event: audit` with `id: seq`; resumes from `Last-Event-ID` |
| POST | `/api/v1/customers` | owner | register a shop (JSON); its next message is served as a known customer |
| PATCH | `/api/v1/customers/{id}` | owner | edit a shop: name, number, area, language, price list, credit terms, GSTIN, block (`sender_tier`) |
| GET, POST, DELETE | `/api/v1/customers/{id}/aliases` | owner | phrases a shop uses for particular SKUs; taught phrases feed the matcher at once |
| POST | `/api/v1/stock/{sku_id}/adjust` | owner | JSON `{delta_pieces \| set_on_hand, reason}`; never below reserved pieces |
| POST | `/api/v1/orders/{id}/dispatch` | owner | dispatch an approved order, consume reserved stock and notify the shop |
| POST | `/api/v1/orders/{id}/deliver` | owner | record delivery of a dispatched order and notify the shop |
| GET | `/api/v1/invoices?customer_id=&status=` | owner | invoice balances, optionally filtered by shop and `open` or `paid` |
| GET | `/api/v1/invoices/{id}` | owner | one invoice with per-line and total GST breakdown |
| POST | `/api/v1/payments` | owner | record a verified receipt and allocate it oldest-invoice-first |
| GET | `/api/v1/payments?customer_id=` | owner | receipts with invoice allocations and unallocated balances |
| GET | `/api/v1/payment-claims` | owner | shop claims with message text and review status |
| POST | `/api/v1/payment-claims/{id}/confirm` | owner | confirm a pending claim and post the verified receipt |
| POST | `/api/v1/payment-claims/{id}/reject` | owner | reject a pending claim, optionally with a note |
| GET | `/api/v1/exports/tally.xml?from=&to=&customer_id=&include_exported=` | owner | approved invoices as Tally Prime sales vouchers; records a batch and audits `invoices_exported`; skips invoices already exported to Tally unless `include_exported` |
| GET | `/api/v1/exports/invoices.csv?from=&to=&customer_id=&include_exported=` | owner | the same invoices as one CSV row per line (GSTIN, HSN, taxable value, tax) for Marg, Busy or Excel; tracked separately from Tally |
| GET | `/api/v1/exports/tally-masters.xml` | owner | shops, stock items, units and GST ledgers to import once into a fresh Tally company |
| GET | `/api/v1/exports/batches?limit=` | owner | recent exports, invoices not yet exported per format, exported invoices voided since |
| GET | `/api/v1/followups/payment-reminders` | owner | overdue shops with tier, ledger figures, the exact reminder text (or call note), skip reasons and why; open call tasks |
| POST | `/api/v1/followups/payment-reminders/send` | owner | JSON `{customer_ids: [...]}` or `{all: true}`; gated reminders, owner call tasks past 30 days, blocked attempts audited |
| GET | `/api/v1/followups/payment-reminders/history?customer_id=&limit=` | owner | audited follow-ups (sent, blocked, call task), newest first |
| GET | `/api/v1/insights/together/{sku_id}` | owner | other SKUs bought by the same shops, ranked by lift |
| GET | `/api/v1/insights/recommendations/{customer_id}` | owner | untried SKUs bought by comparable shops, with a reason |
| GET | `/api/v1/insights/dormant?days=` | owner | previous buyers dormant at least this many days (default 30), with usual items |
| GET | `/api/v1/insights/share?by=brand\|category&area=` | owner | sales value share by brand or category, for one area or all areas |
| POST | `/api/v1/insights/resync` | owner | rebuild from seed history and approved orders |
| POST | `/api/v1/replenishment/drafts` | owner | forecast and save one supplier's draft PO, including held lines and reasons |
| GET | `/api/v1/replenishment/drafts?limit=&offset=` | owner | saved drafts and receipt timestamps |
| GET | `/api/v1/replenishment/drafts/{id}` | owner | one draft with its audit trail |
| POST | `/api/v1/replenishment/drafts/{id}/approve` | owner | approve an orderable draft |
| POST | `/api/v1/replenishment/drafts/{id}/reject` | owner | reject an undecided draft |
| POST | `/api/v1/replenishment/drafts/{id}/receive` | owner | receive the full approved quantity into stock |
| GET, PUT | `/api/v1/settings/pricing-policy` | owner | read or update agent band, negotiation rounds, offer validity and MOV |
| GET, PUT | `/api/v1/settings/rules-policy` | owner | read or update order decision thresholds |
| PUT | `/api/v1/customers/{id}/credit` | owner | update the shop's credit limit and days |
| GET | `/api/docs`, `/api/openapi.json` | none | interactive API docs and the OpenAPI schema |
| GET | `/ops/metrics` | owner | order counts by status, durable inbox (pending / done / failed), worker queue, WhatsApp status counts, delivery failures, audit-chain check |
| GET | `/health` | none | `ok`, `warming` or `degraded` (200); 503 if the runtime could not be built |
| GET | `/` | none | redirects to `/owner` |

"owner" auth means HTTP Basic auth with `OWNER_DASHBOARD_TOKEN` as the password (any user name), or `Authorization: Bearer <OWNER_DASHBOARD_TOKEN>` (what a frontend calling `/api/v1` sends). `CORS_ALLOW_ORIGINS` (comma-separated) lists the browser origins allowed to call the API. Money in API responses comes as `{"paise": n, "display": "₹…"}`. Without a token the pages are open only on an offline install (fake providers, no WhatsApp or Neo4j). A server that uses any of these services answers 503 until a token is set.

The dashboard's Approve and Reject buttons do not change orders themselves. Each form carries a signed button payload for the exact order version on screen. The route checks it and queues a synthetic owner tap through the same pipeline path as a WhatsApp tap. That gives CSRF protection and stale-page protection, with no second code path.

The fulfilment routes take a JSON object. Send `{}` or include an integer `expected_version` from the order API. Payments take `customer_id`, integer `amount_paise`, `mode` (`cash`, `upi`, `cheque` or `neft`), an optional `reference` and `received_on` (YYYY-MM-DD). Claim confirmation uses the same receipt fields and takes the shop from the claim. The rejection body takes an optional `note`. Stale order versions, invalid transitions, resolved claims and duplicate payment references for the same shop and mode return HTTP 409. Use a stable reference when retrying a receipt. Opening invoices expose their balance and dates with empty lines and null GST totals because the seed provides only opening balances.
### Replenishment requests

Create a draft with a `terms` array containing each SKU's `sku_id`, `supplier_id`, `lead_time_days`, `case_pack`, and `price_per_case_paise`. Use one supplier per request. Terms also accept `moq_cases`, `shelf_life_days`, `new_launch`, and `discontinued`. Optional `cash_budget_paise` caps the draft, and optional `trigger_order_id` identifies an approved sales order whose shortfall should count as backorders. The forecast uses available stock, approved but unreceived POs, and the last 56 days of approved sales, with seed purchase history as the planner's fallback.

Approve and reject accept an optional `{"note": "..."}`. Approval records the owner's decision. Call receive with no body after verifying delivery of every approved line. Receive adds the approved pieces to on-hand stock in one transaction, and a retry returns the original receipt timestamp.

### Owner settings requests

Send the fields to change in a pricing or rules PUT. Pricing accepts `agent_band_bp`, `max_negotiation_rounds`, `offer_validity_hours`, and `mov_paise_by_tier` (for example, `{"retailer": 300000}`). Responses show the effective policy with formatted amounts under `mov_by_tier`. A credit PUT takes both `credit_limit_paise` and `credit_days`. Existing invoices keep their recorded due dates.

Changes are audited with the previous and new values, applied to subsequent pipeline messages, and loaded from the database on restart.

## Pipeline

`Pipeline(world, store, providers, settings).handle(message, media_bytes=None) -> list[GateResult]` returns every gate result, released or held.

| Step | Module | Status |
|---|---|---|
| 1. claim / dedupe the message id | `orders.Store.claim_message` | wired (the webhook claims before acknowledging) |
| 2. sender tier: blocked → silence; unknown → enquiry-only notice | `domain`, `replies.render_notice` | wired |
| 3. button taps: verify the HMAC, load the order, check who tapped and the version, then act | `channels.buttons`, `orders.transition` | wired |
| 4. any input to text, with both voice readings | `intake.to_text` | wired |
| 5. intent and lines; second reading compared | `extraction.extract`, `compare_readings` | wired. Falls back to `parsing.rule_extract` while `extraction` has no `extract` |
| 6. near-duplicate check (content, photo pHash) | `orders.content_fingerprint`, `image_fingerprint` | wired |
| 7. SKU per line | `matching.Matcher` | wired |
| 8. decide; move the order; reserve stock under one lock | `rules.decide` + `pricing.PriceEngine`, `orders.status_for_action` | wired |
| 9. price asks; owner card when `needs_owner` | `pricing.PriceEngine.evaluate_ask`, `owner_approve` | wired |
| 10. render and gate every message | `replies.render*`, `replies.OutboundGate` | wired |
| 11. save, audit, send | `orders.Store`, `Outbox` | wired |

**Order lifecycle.** A read-back with Haan / Badlav / Cancel buttons is sent and stock is reserved. "Haan" moves the order to AWAITING_OWNER_APPROVAL and sends the owner a card. The owner's Approve (WhatsApp, web chat or dashboard) moves it to APPROVED with `OWNER_APPROVED`, and the shop gets the "order pakka" message. The approved order is invoiced immediately. The owner then records dispatch and delivery. Approval first checks credit again in the same transaction, against the shop's balance at that moment (another of its orders may have been invoiced since the draft). If the order no longer fits, it is not invoiced: it becomes a credit hold (`approval_credit_recheck_failed` in the audit log, with the before and after figures), the shop gets the usual hold notice through the gate, and the owner gets a new card and a note. Once the owner has lifted the hold as below, the next approval goes through and is audited as `approval_credit_override_used`. Approving a credit hold lifts the hold; it does not approve the order. The tap is refused if the hold has a reason other than credit (an unknown or blocked sender). Otherwise the override is recorded as an `owner_override` audit event and the order is decided again with `DecisionContext.owner_credit_override`. The credit and overdue reasons give way to `OWNER_CREDIT_OVERRIDE`, but stock, matching and quantity rules still apply. So the order moves on to the read-back (HELD → AWAITING_OWNER_APPROVAL → AWAITING_CUSTOMER_CONFIRMATION), or to NEEDS_CLARIFICATION if a question is still open. Either way it still needs both human gates. Every later re-decide reads the event back, so answering the question does not bring the hold back. Rejecting a hold cancels it.

**Durable inbox.** The webhook stores each new message with `orders.Store.enqueue_inbound` (claim and keep, one transaction) before it acknowledges either WhatsApp provider. The worker settles it with `finish_inbound` (done, or one more failed attempt; three failures park it as `failed`). At startup `Runtime.replay_inbox` queues every message still pending.

**Expiry.** `Runtime.sweep` calls `orders.Store.expire_stale` before the worker handles a message, and a background task calls it on the same cadence when no message arrives. It runs at most once per `SWEEP_INTERVAL` (5 minutes), and never runs twice at once. An order left in NEEDS_CLARIFICATION or AWAITING_CUSTOMER_CONFIRMATION for `READBACK_TIMEOUT` (12 hours) moves to EXPIRED, its stock is released, and an `order_expired` audit entry is written. A later tap on its buttons gets the stale-button notice. A failed sweep is logged and never blocks the message.

**Questions.** `rules.decide` asks instead of guessing. A tap on `clarify.<line>.<option>` is applied as `rules` documents:

- `sku` sets the SKU.
- `unit` sets the unit.
- `quantity` sets the quantity in the line's unit.
- `asr` takes `line|qty|unit`, or `reading:<key>` for a whole-message question. When the two voice readings found different lines, the pipeline records both transcripts as a `readings` audit event (`records.py`). `rules` offers one button per reading. The chosen transcript is read again (`extract`, then `matching`), and its lines replace the order's.
- `duplicate`: "new" drops `POSSIBLE_DUPLICATE_ORDER` and `FORWARDED_MESSAGE`; "same as before" cancels the draft.

Quantity, unit and per-line reading answers mark the line `CUSTOMER_CONFIRMED`, so the history check does not ask again. Then the order is decided again.

**Safety properties.**

- No model output reaches a customer without the gate.
- Owner cards use a gate without the kill switch, so the owner can still act while customers are frozen. They are still checked for unapproved figures.
- A held reply is replaced by a neutral "team will reply" notice, and the owner is told why. Under the kill switch, nothing goes out.
- The kill switch is audited and restored on restart.
- Logs and audit payloads carry hashed phone numbers, not raw ones.

## Worker

`SenderSerialWorker` keeps one FIFO per sender and one drain task while that sender has work. Handlers run in a thread pool because the pipeline is synchronous. One shop's messages are handled strictly in order ("2 peti Maggi", then "nahi, 3 kar do"). Different shops run in parallel. A per-order lock serialises a shop's tap against the owner's tap on the same order. The decide-and-reserve step runs under a stock lock, so two shops racing for the last cartons get one full fill and one part fill.

## Files

| File | Contents |
|---|---|
| `main.py` | `create_app`, lifespan (worker start/stop, background warm-up), `/health` |
| `runtime.py` | `Runtime` (world, store, pipeline, channels, worker, the expiry sweep), `build_runtime` |
| `worker.py` | `SenderSerialWorker`, `Job` |
| `pipeline.py` | `Pipeline`: routing, order flow, decide, render, gate, send |
| `approvals.py` | button taps: confirm / change / cancel / accept / clarify, approve / reject / edit |
| `clarify.py` | applying an answer to a rules clarification, including a whole-message reading |
| `records.py` | facts later decisions need, kept in the audit log: the owner's credit override, both voice readings |
| `negotiation.py` | price asks, owner price cards, accepting an offer |
| `order_ops.py`, `notices.py`, `outbox.py`, `lazy.py` | small helpers, fixed notices, channel routing, lazy module import |
| `routes_webhook.py`, `routes_owner.py`, `routes_chat.py` | channel and dashboard HTTP routes |
| `routes_api.py`, `routes_ledger.py` | owner JSON API |
| `routes_exports.py` | invoice exports for Tally and CSV (see `thokdesk/exports/README.md`) |
| `routes_webhook.py`, `routes_owner.py`, `routes_chat.py` | HTTP routes |
| `routes_insights.py` | owner JSON API for sales insights and graph resync |
| `followups.py`, `routes_followups.py` | payment follow-ups: plan from the ledger, gate, send, audit; optional daily run from the sweep (`thokdesk/followups`) |
| `views.py`, `web.py`, `security.py` | dashboard view models, templates, auth and signed form tokens |
| `demo.py` | the scripted offline conversation behind `thokdesk demo` |
| `templates/`, `static/` | Jinja2 pages, one stylesheet, the web-chat script |

## Running

```sh
scripts/run_dev.sh            # or scripts/run_dev.ps1 on Windows: http://127.0.0.1:8000/owner and /chat
uv run thokdesk demo          # scripted offline conversation, printed
uv run thokdesk warm-up       # one tiny call per configured model, with latencies
docker build -t thokdesk . && docker run --rm -p 8000:8000 --env-file .env thokdesk
```

Render: `render.yaml` defines one Docker web service with its health check at `/health`. Set `DATABASE_URL` to Postgres; the container disk is ephemeral.

## Limitations

- A question with no options (no product matched, or the readings disagreed but only one transcript is left) needs the shop to send the order again. The new message becomes a new order. The old one stays in NEEDS_CLARIFICATION until the expiry sweep closes it.
- Expiry runs only while messages arrive, because the sweep rides on the worker. A quiet server keeps stale reservations until the next message. Expired orders are not announced to the shop.
- A price ask on an item the shop has just ordered starts its own order with a negotiation. It is not folded into the open order.
- The web chat's owner persona and the dashboard share one password. There are no per-user accounts.

**Master data.** Owner edits (new shops, shop changes, taught phrases) are stored in the `master_records` table and applied to the running world in place by `app.master_data.MasterData`; `build_runtime` re-applies them over the seed at startup. Each change writes an audit entry (`customer_created`, `customer_updated`, `alias_taught`, `alias_forgotten`, `stock_adjusted`).


### WhatsApp health and delivery status

`/api/v1/whatsapp/health` returns `{"configured": false}` until the access token, phone ID and
WABA ID are set. The configured response contains `can_send_message` (Meta's status or null),
`errors` (entity, code, description and solution), `app_subscribed`, and the selected account
and phone fields in `waba` and `phone_number`. Set `WHATSAPP_APP_ID` for the subscription check
to match your app. An unsuccessful Graph request returns HTTP 502.

`/api/v1/outbound/failures` returns `items` and `next`. Pass `next` as `after` to fetch older
failures. A null `next` marks the end. Failure events also appear in `/api/v1/audit` as
`delivery_status_failed`.

`/ops/metrics` includes `delivery_failures_persisted` from the audit log and
`delivery_statuses` with `sent`, `delivered` and `read` callback counts for the current process.
The existing `delivery_failures` counts the last 20 failures retained for the dashboard.
