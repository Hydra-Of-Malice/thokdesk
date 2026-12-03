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
| `append_audit(event, payload, *, order_id=None) -> hash` | appends a hash-chained entry and returns the new head hash |
| `audit_log(order_id=None)`, `verify_audit_chain()` | reads entries; checks the chain |
| `record_fingerprint(customer_id, fp, order_id) -> earlier_order_id \| None` | near-duplicate check within the window |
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
  HELD ─────────────────────────── owner override ──► AWAITING_OWNER_APPROVAL
  HELD ─────────────────────────── cancel ──────────► CANCELLED
  APPROVED ─────────────────────── cancel ──────────► CANCELLED  (before dispatch; release stock)

Side exits
  ──► HELD       from NEEDS_CLARIFICATION, AWAITING_CUSTOMER_CONFIRMATION (a re-decide hits a rule)
  ──► REJECTED   from RECEIVED, NEEDS_CLARIFICATION, AWAITING_CUSTOMER_CONFIRMATION,
                 AWAITING_OWNER_APPROVAL
  ──► CANCELLED  from the same four states
  ──► EXPIRED    from NEEDS_CLARIFICATION, AWAITING_CUSTOMER_CONFIRMATION, AWAITING_OWNER_APPROVAL

  REJECTED, CANCELLED and EXPIRED are terminal.
```

The full table is `TRANSITIONS` in `state_machine.py`, and `tests/orders/test_state_machine.py` checks all 81 (src, dst) pairs.

- **Owner approval is the only path to APPROVED.** The only edge into APPROVED leaves AWAITING_OWNER_APPROVAL, and it also requires `reason=ReasonCode.OWNER_APPROVED`.
- **HELD** can only go to AWAITING_OWNER_APPROVAL (owner override) or CANCELLED.
- `transition` returns a new `Order` with `version + 1`, `updated_at` set to `at` or now (UTC), and the reason appended. Buttons carry the version, so a tap on an older read-back is stale.
- `status_for_action`: ACCEPT and PART_FILL → AWAITING_CUSTOMER_CONFIRMATION (never straight to approval), ASK → NEEDS_CLARIFICATION, HOLD → HELD, REJECT → REJECTED.

## Schema

All SQL is portable: there are no SQLite-only statements. SQLite is the default, `sqlite://` gives an in-memory store for tests, and PostgreSQL works through `DATABASE_URL=postgresql+psycopg://...`. The `psycopg` driver comes from the optional extra: `uv sync --extra postgres`.

| Table | Columns | Keys and constraints |
|---|---|---|
| `processed_messages` | `message_id` str(255), `created_at` timestamptz | PK `message_id` |
| `orders` | `order_id` str(64), `customer_id`, `status`, `version` int, `data` text (Order JSON), `created_at`, `updated_at` | PK `order_id`; index on `customer_id`, `status`, `updated_at` |
| `order_versions` | `id`, `order_id`, `version`, `status`, `data`, `recorded_at` | unique (`order_id`, `version`); append-only |
| `stock` | `sku_id`, `on_hand` int, `reserved` int | PK `sku_id`; check `on_hand >= 0`, `reserved >= 0` |
| `stock_reservations` | `order_id`, `sku_id`, `pieces`, `created_at` | PK (`order_id`, `sku_id`); makes reserve and release idempotent |
| `audit_log` | `seq`, `created_at` (ISO-8601 UTC text), `event`, `order_id`, `payload` (canonical JSON), `prev_hash`, `hash` | PK `seq`; **unique `prev_hash`**, unique `hash` |
| `fingerprints` | `id`, `customer_id`, `fingerprint`, `order_id`, `created_at` | unique (`customer_id`, `fingerprint`, `order_id`); index (`customer_id`, `created_at`) |

`stock_reservations` was added to the planned tables. Without it, `release_stock` could not know what a partial reserve actually took, and a retried `reserve_stock` would reserve twice.

## How the guarantees are enforced

- **No oversell.** Each SKU is reserved with `UPDATE stock SET reserved = reserved + :qty WHERE sku_id = :sku AND on_hand - reserved >= :qty`. If that matches no row, the store reads what is left (`SELECT ... FOR UPDATE`, which SQLite ignores; SQLite already holds its write lock at that point) and reserves it with a second conditional update. SKUs are locked in sorted order, so concurrent orders cannot deadlock. The tests use real threads on a file-backed SQLite database in WAL mode: two orders race for the last 3 cases, and 16 orders race for 25 pieces.
- **Idempotent webhooks.** `processed_messages.message_id` is the primary key, so 16 concurrent claims of one id produce exactly one `True`.
- **Optimistic versioning.** The update is conditional on the stored version, so two writers starting from the same version cannot both win.
- **Audit chain.** `hash = sha256(prev_hash + canonical_json({created_at, event, order_id, payload}))`, and the first entry's `prev_hash` is 64 zeros. Because `prev_hash` is unique, two writers racing on the same head cannot fork the chain: the loser gets an `IntegrityError` and retries on the new head. `verify_audit_chain` detects any edited field, a re-hashed entry, a deleted middle entry and an unlinked inserted entry.
- **Near-duplicates.** Content fingerprints must be equal. Image fingerprints match within `max_image_distance` bits of Hamming distance: a re-sent JPEG of a chit is 0–2 bits away, a different chit about 30. Matches count only inside `duplicate_window` (30 minutes by default) and only for the same customer.

## Limitations

- The audit chain is not keyed. Someone with write access who knows the scheme can truncate the newest entries or append correctly chained fakes. Keep the head hash returned by `append_audit` somewhere else (for example the owner's WhatsApp), or switch to an HMAC with a secret.
- `content_fingerprint` hashes the draft text, as the contract specifies, so "parle ji" and "parle-g" differ. A fingerprint over matched SKU ids would catch more resends.
- In-memory SQLite (`sqlite://`) shares one connection across the process and is for single-threaded tests only. Use a file URL for anything concurrent.
- `seed_stock` overwrites `reserved` as given; do not run it while reservations are live unless the levels already include them.
- PostgreSQL behaviour is designed for (`FOR UPDATE`, conditional updates, unique keys) but is tested here only on SQLite.
