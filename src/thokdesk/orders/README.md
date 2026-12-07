# `thokdesk.orders`: lifecycle, persistence, idempotency and the audit log

## Public API

```python
from thokdesk.orders import (
    can_transition,  # (src, dst) -> bool
    transition,  # (order, dst, *, reason=None, at=None) -> Order; version + 1; raises InvalidTransition
    status_for_action,  # OrderAction -> OrderStatus (where an order goes after rules.decide)
    InvalidTransition,
    TRANSITIONS,
    TERMINAL_STATUSES,
    AWAITING_CUSTOMER,  # {NEEDS_CLARIFICATION, AWAITING_CUSTOMER_CONFIRMATION}: the shop's turn
    Store,
    StaleOrderVersion,
    content_fingerprint,  # (customer_id, lines: list[OrderLineDraft]) -> "c1:<sha256>"
    image_fingerprint,  # (image_bytes) -> "p1:<64-bit pHash hex>"
)
```

`Store(database_url, *, clock=utc_now, duplicate_window=timedelta(minutes=30), max_image_distance=6)`:

| Method | Behaviour |
|---|---|
| `create_all()` | creates any missing tables |
| `claim_message(message_id) -> bool` | atomic insert; returns `False` for a webhook retry or duplicate (an `IntegrityError` on the unique key) |
| `save_order(order)` | upserts the order and appends one `order_versions` row per version. Saving the identical order again does nothing. A changed order with a version that is not higher raises `StaleOrderVersion` |
| `get_order(id)`, `order_history(id)` | the latest version; every saved version, oldest first |
| `open_orders_for(customer_id)` | orders not in a terminal state, oldest first |
| `list_orders(status=None, limit=100)` | most recently updated first |
| `seed_stock(levels)`, `stock_snapshot()` | sets absolute stock levels; reads current levels |
| `reserve_stock(order) -> {sku: pieces}` | atomic, partial when stock is short, idempotent per order |
| `release_stock(order)` | gives back the order's reservation; safe to repeat |
| `export_invoices(target, filters) -> ExportBatch` | picks invoices for a Tally or CSV export, records the batch and audits `invoices_exported` in one transaction; each invoice goes to a target once unless `include_exported` (`exports.py`, see `thokdesk/exports/README.md`) |
| `export_status(limit=10)` | recent export batches, invoices not yet exported per target, exported invoices voided since |
| `approve_order(order, customer, catalogue, today, *, channel, policy=None, owner_credit_override=False) -> Order` | rechecks credit, then approves, reserves and invoices in one transaction; returns the order HELD instead when the recheck fails (see below) |
| `append_audit(event, payload, *, order_id=None) -> hash` | appends a hash-chained entry and returns the new head hash |
| `audit_log(order_id=None)`, `verify_audit_chain()` | reads entries; checks the chain |
| `record_fingerprint(customer_id, fp, order_id) -> earlier_order_id \| None` | near-duplicate check within the window |
| `expire_stale(*, now=None, older_than, statuses=AWAITING_CUSTOMER) -> [order_id]` | expires orders the shop left waiting (see below) |
| `close()` | disposes of the connection pool |

## State machine

```
Main flow (⟲ = may repeat into itself, with a new version)

  RECEIVED ─┬─ ask ─────────────────► NEEDS_CLARIFICATION ⟲
            ├─ accept / part-fill ──► AWAITING_CUSTOMER_CONFIRMATION ⟲
            └─ hold ────────────────► HELD

  NEEDS_CLARIFICATION ─────────── answered ─────────► AWAITING_CUSTOMER_CONFIRMATION
  AWAITING_CUSTOMER_CONFIRMATION ─ buyer changes ───► NEEDS_CLARIFICATION
  AWAITING_CUSTOMER_CONFIRMATION ─ buyer taps Haan ─► AWAITING_OWNER_APPROVAL
  AWAITING_OWNER_APPROVAL ──────── owner edits ─────► AWAITING_CUSTOMER_CONFIRMATION
  AWAITING_OWNER_APPROVAL ════ owner approves ══════► APPROVED   (only way in; reason OWNER_APPROVED)
  AWAITING_OWNER_APPROVAL ──────── credit recheck ──► HELD       (approval failed the credit rules)
  HELD ─────────────────────────── owner override ──► AWAITING_OWNER_APPROVAL
  HELD ─────────────────────────── cancel ──────────► CANCELLED
  APPROVED ── owner dispatches ──► DISPATCHED ── owner records delivery ──► DELIVERED
  APPROVED ─────────────────────── cancel ──────────► CANCELLED  (before dispatch; release stock)

Side exits
  ──► HELD       from NEEDS_CLARIFICATION, AWAITING_CUSTOMER_CONFIRMATION (a re-decide hits a rule)
  ──► REJECTED   from RECEIVED, NEEDS_CLARIFICATION, AWAITING_CUSTOMER_CONFIRMATION,
                 AWAITING_OWNER_APPROVAL
  ──► CANCELLED  from the same four states
  ──► EXPIRED    from NEEDS_CLARIFICATION, AWAITING_CUSTOMER_CONFIRMATION, AWAITING_OWNER_APPROVAL

  REJECTED, CANCELLED, EXPIRED and DELIVERED are terminal.
```

The full table is `TRANSITIONS` in `state_machine.py`, and `tests/orders/test_state_machine.py` checks all (source, destination) pairs.

- **Owner approval is the only path to APPROVED.** The only edge into APPROVED leaves AWAITING_OWNER_APPROVAL, and it also requires `reason=ReasonCode.OWNER_APPROVED`.
- **HELD** can only go to AWAITING_OWNER_APPROVAL (owner override) or CANCELLED.
- AWAITING_OWNER_APPROVAL → HELD is taken only by `approve_order` when the credit recheck fails.
- `transition` returns a new `Order` with `version + 1`, `updated_at` set to `at` or now (UTC), and the reason appended. Buttons carry the version, so a tap on an older read-back is stale.
- `status_for_action`: ACCEPT and PART_FILL → AWAITING_CUSTOMER_CONFIRMATION (never straight to approval), ASK → NEEDS_CLARIFICATION, HOLD → HELD, REJECT → REJECTED.

## Credit recheck at approval

The draft decision checks credit against the shop's balance on the day it is drafted. Two pending orders from one shop can each pass against the same headroom, and approving the first uses it up. So `approve_order` runs the credit rules again inside the approval transaction, before anything is invoiced. It uses the same code as the draft (`rules.ledger_summary` and `rules.credit_check`) on the shop's open invoices read in that transaction, with this order's subtotal and the owner's `RulesPolicy` (default `RulesPolicy()`).

- **Passes:** approval goes ahead as before (APPROVED, reservation, `owner_approved`, invoice).
- **Fails** (outstanding + this order is over the limit, or an invoice is now past the overdue grace): nothing is invoiced. The order moves to HELD (version + 1) with `CREDIT_LIMIT_EXCEEDED` and/or `OVERDUE_INVOICE` added to its reason codes, its stock reservation is released (a held order keeps no stock, as on a hold at draft time), and an `approval_credit_recheck_failed` entry records `reasons`, `as_of`, `order_value_paise`, `outstanding_before_paise`, `outstanding_after_paise`, `credit_limit_paise`, `headroom_paise`, `overdue_paise`, `oldest_overdue_days`, `overdue_grace_days`, the rule `explanation` lines, `status`, `version`, `from_status`, `via` and `released`. The held order is returned, so callers must check its status.
- **Fails, but `owner_credit_override=True`** (the caller passes it only when the owner has lifted this order's credit hold, recorded in the audit log): approval goes ahead and an `approval_credit_override_used` entry with the same figures is written before `owner_approved`.

The check and the invoice share one transaction, so two approvals racing on one shop's headroom cannot both invoice: SQLite takes the writer lock before reading, and PostgreSQL's SERIALIZABLE isolation fails one of them, which is retried against the other's invoice (tested with threads on both backends). The SQL is the existing portable invoice query.

## Expiring unanswered orders

A read-back reserves stock until the shop answers, and a shop that never answers would hold it forever. `Store.expire_stale(older_than=...)` is the sweep. It picks orders whose status is in `statuses` (default `AWAITING_CUSTOMER`: waiting for an answer or for the read-back confirmation) and whose `updated_at` is `older_than` or more before `now` (default: the store clock). For each one, in a single transaction, it:

1. moves the order to **EXPIRED** through `transition` (version + 1, so its buttons go stale; no reason code, the status says it);
2. releases its stock reservation;
3. appends an `order_expired` audit entry: `status`, `version`, `from_status`, `idle_seconds`, `older_than_seconds` and `released` (pieces per SKU).

It returns the expired order ids, longest-waiting first. An order that changed after it was listed (the shop tapped "Haan" meanwhile) fails the version check and is left alone, so concurrent sweeps expire each order once (tested with threads). Orders waiting for the owner (AWAITING_OWNER_APPROVAL, HELD) never expire here. Statuses that cannot move to EXPIRED, and a timeout that is not positive, raise `ValueError`. The timestamps are compared in Python on the order's own aware `updated_at`, so every database backend agrees. The app runs the sweep on a cadence; the timeout is its choice.

## Schema

The schema and queries use SQLAlchemy Core. Audited fulfilment and ledger writes acquire a writer lock before reads on SQLite and retry serializable transactions on PostgreSQL. SQLite is the default, `sqlite://` gives an in-memory store for tests, and PostgreSQL works through `DATABASE_URL=postgresql+psycopg://...`. The `psycopg` driver comes from the optional extra: `uv sync --extra postgres`.

| Table | Columns | Keys and constraints |
|---|---|---|
| `processed_messages` | `message_id` str(255), `created_at` timestamptz | PK `message_id` |
| `orders` | `order_id` str(64), `customer_id`, `status`, `version` int, `data` text (Order JSON), `created_at`, `updated_at` | PK `order_id`; index on `customer_id`, `status`, `updated_at` |
| `order_versions` | `id`, `order_id`, `version`, `status`, `data`, `recorded_at` | unique (`order_id`, `version`); append-only |
| `twilio_reply_options` | `sender_id`, last allocated option number, pending options and expiries (JSON) | PK `sender_id` |
| `stock` | `sku_id`, `on_hand` int, `reserved` int | PK `sku_id`; check `on_hand >= 0`, `reserved >= 0` |
| `stock_reservations` | `order_id`, `sku_id`, `pieces`, `created_at` | PK (`order_id`, `sku_id`); makes reserve and release idempotent |
| `invoices` | `invoice_id`, `customer_id`, `order_id`, issue and due dates, issue timestamp, gross amount, opening paid amount, GST state and lines, void timestamp | PK `invoice_id`, unique `order_id` for order invoices |
| `payments` | `payment_id`, `customer_id`, amount, mode, reference, receipt date | PK `payment_id`, unique non-null reference per shop and mode |
| `payment_allocations` | `payment_id`, `invoice_id`, amount applied | PK (`payment_id`, `invoice_id`) |
| `payment_claims` | `claim_id`, inbound message and shop, text, receipt timestamp, review status, payment, decision timestamp and note | PK `claim_id`, unique inbound message and linked payment |
| `export_batches` | `batch_id`, `target` (`tally` or `csv`), `created_at`, `filters` (JSON), `invoice_count`, `amount_paise` | PK `batch_id`; index on `target` |
| `export_batch_invoices` | `batch_id`, `invoice_id` | PK (`batch_id`, `invoice_id`); index on `invoice_id`; which invoices each export carried |
| `audit_log` | `seq`, `created_at` (ISO-8601 UTC text), `event`, `order_id`, `payload` (canonical JSON), `prev_hash`, `hash` | PK `seq`; **unique `prev_hash`**, unique `hash` |
| `fingerprints` | `id`, `customer_id`, `fingerprint`, `order_id`, `created_at` | unique (`customer_id`, `fingerprint`, `order_id`); index (`customer_id`, `created_at`) |

`stock_reservations` was added to the planned tables. Without it, `release_stock` could not know what a partial reserve actually took, and a retried `reserve_stock` would reserve twice.

## How the guarantees are enforced

- **No oversell.** Each SKU is reserved with `UPDATE stock SET reserved = reserved + :qty WHERE sku_id = :sku AND on_hand - reserved >= :qty`. If that matches no row, the store reads what is left (`SELECT ... FOR UPDATE`, which SQLite ignores; SQLite already holds its write lock at that point) and reserves it with a second conditional update. SKUs are locked in sorted order, so concurrent orders cannot deadlock. The tests use real threads on a file-backed SQLite database in WAL mode: two orders race for the last 3 cases, and 16 orders race for 25 pieces.
- **Idempotent webhooks.** `processed_messages.message_id` is the primary key, so 16 concurrent claims of one id produce exactly one `True`.
- **Optimistic versioning.** The update is conditional on the stored version, so two writers starting from the same version cannot both win.
- **Audit chain.** `hash = sha256(prev_hash + canonical_json({created_at, event, order_id, payload}))`, and the first entry's `prev_hash` is 64 zeros. Because `prev_hash` is unique, two writers racing on the same head cannot fork the chain: the loser gets an `IntegrityError` and retries on the new head. `verify_audit_chain` detects any edited field, a re-hashed entry, a deleted middle entry and an unlinked inserted entry.
- **Near-duplicates.** Content fingerprints must be equal. A line's asked unit price (`asked_unit_price_paise`) is part of its content: "maggi 100 peti" and the negotiation "maggi 100 peti 116 lagao" get different fingerprints, while a re-sent identical ask still matches. Lines without an asked price hash exactly as before. Image fingerprints match within `max_image_distance` bits of Hamming distance: a re-sent JPEG of a chit is 0–2 bits away, a different chit about 30. Matches count only inside `duplicate_window` (30 minutes by default) and only for the same customer.

## Limitations

- The audit chain is not keyed. Someone with write access who knows the scheme can truncate the newest entries or append correctly chained fakes. Keep the head hash returned by `append_audit` somewhere else (for example the owner's WhatsApp), or switch to an HMAC with a secret.
- `content_fingerprint` hashes the draft text, as the contract specifies, so "parle ji" and "parle-g" differ. A fingerprint over matched SKU ids would catch more resends.
- The asked price is in the fingerprint, rather than skipping the check for price asks, because a price ask with product lines still becomes an order with a read-back and a stock reservation. A re-sent ask must still be caught, and a safety check should not depend on the intent classifier, which is heuristic.
- In-memory SQLite (`sqlite://`) shares one connection across the process and is for single-threaded tests only. Use a file URL for anything concurrent.
- `seed_stock` overwrites `reserved` as given; do not run it while reservations are live unless the levels already include them.
- PostgreSQL behaviour is designed for (`FOR UPDATE`, conditional updates, unique keys) but is tested here only on SQLite.
