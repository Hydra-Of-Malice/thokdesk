"""Database schema (SQLAlchemy Core). Portable across SQLite and PostgreSQL.

Timestamps that feed a hash are stored as ISO-8601 UTC text so they read back byte-for-byte on
every backend. Other timestamps use ``DateTime(timezone=True)``.
"""

from __future__ import annotations

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
)

metadata = MetaData()

processed_messages = Table(
    "processed_messages",
    metadata,
    Column("message_id", String(255), primary_key=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
)

orders = Table(
    "orders",
    metadata,
    Column("order_id", String(64), primary_key=True),
    Column("customer_id", String(64), nullable=False, index=True),
    Column("status", String(40), nullable=False, index=True),
    Column("version", Integer, nullable=False),
    Column("data", Text, nullable=False),  # Order.model_dump_json()
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False, index=True),
)

order_versions = Table(
    "order_versions",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("order_id", String(64), nullable=False),
    Column("version", Integer, nullable=False),
    Column("status", String(40), nullable=False),
    Column("data", Text, nullable=False),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("order_id", "version", name="uq_order_versions_order_version"),
)

stock = Table(
    "stock",
    metadata,
    Column("sku_id", String(64), primary_key=True),
    Column("on_hand", Integer, nullable=False),
    Column("reserved", Integer, nullable=False, default=0),
    CheckConstraint("on_hand >= 0", name="ck_stock_on_hand"),
    CheckConstraint("reserved >= 0", name="ck_stock_reserved"),
)

stock_reservations = Table(
    "stock_reservations",
    metadata,
    Column("order_id", String(64), primary_key=True),
    Column("sku_id", String(64), primary_key=True),
    Column("pieces", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("pieces >= 0", name="ck_stock_reservations_pieces"),
)

audit_log = Table(
    "audit_log",
    metadata,
    Column("seq", Integer, primary_key=True, autoincrement=True),
    Column("created_at", String(40), nullable=False),  # ISO-8601 UTC, part of the hash
    Column("event", String(100), nullable=False),
    Column("order_id", String(64), nullable=True, index=True),
    Column("payload", Text, nullable=False),  # canonical JSON
    # Unique: two writers racing on the same head cannot both extend it, so the chain stays linear.
    Column("prev_hash", String(64), nullable=False, unique=True),
    Column("hash", String(64), nullable=False, unique=True),
)

fingerprints = Table(
    "fingerprints",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("customer_id", String(64), nullable=False),
    Column("fingerprint", String(128), nullable=False),
    Column("order_id", String(64), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("customer_id", "fingerprint", "order_id", name="uq_fingerprints_entry"),
    Index("ix_fingerprints_customer_time", "customer_id", "created_at"),
)

inbox = Table(
    "inbox",
    metadata,
    Column("message_id", String(255), primary_key=True),
    Column("sender_id", String(64), nullable=False),
    Column("status", String(16), nullable=False, index=True),  # pending | done | failed
    Column("attempts", Integer, nullable=False, default=0),
    Column("data", Text, nullable=False),  # InboundMessage.model_dump_json()
    Column("error", Text, nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Index("ix_inbox_status_created", "status", "created_at"),
)

master_records = Table(
    "master_records",
    metadata,
    Column("kind", String(32), primary_key=True),  # "customer" | "alias"
    Column("key", String(255), primary_key=True),
    Column("data", Text, nullable=False),  # JSON
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

invoices = Table(
    "invoices",
    metadata,
    Column("invoice_id", String(80), primary_key=True),
    Column("customer_id", String(64), nullable=False, index=True),
    Column("order_id", ForeignKey("orders.order_id"), unique=True),
    Column("issued_on", Date, nullable=False),
    Column("issued_at", DateTime(timezone=True)),
    Column("due_on", Date, nullable=False),
    Column("amount_paise", BigInteger, nullable=False),
    Column("opening_paid_paise", BigInteger, nullable=False, default=0),
    Column("gst_state_code", String(2)),
    Column("lines", JSON, nullable=False),
    Column("voided", DateTime(timezone=True)),
    CheckConstraint("opening_paid_paise BETWEEN 0 AND amount_paise", name="ck_invoice_paid"),
)

payments = Table(
    "payments",
    metadata,
    Column("payment_id", String(64), primary_key=True),
    Column("customer_id", String(64), nullable=False, index=True),
    Column("amount_paise", BigInteger, nullable=False),
    Column("mode", String(8), nullable=False),
    Column("reference", String(128)),
    Column("received_on", Date, nullable=False),
    CheckConstraint("amount_paise > 0", name="ck_payment_amount"),
    UniqueConstraint("customer_id", "mode", "reference", name="uq_payment_reference"),
)

payment_allocations = Table(
    "payment_allocations",
    metadata,
    Column("payment_id", ForeignKey("payments.payment_id"), primary_key=True),
    Column("invoice_id", ForeignKey("invoices.invoice_id"), primary_key=True, index=True),
    Column("amount_paise", BigInteger, nullable=False),
    CheckConstraint("amount_paise > 0", name="ck_allocation_amount"),
)

payment_claims = Table(
    "payment_claims",
    metadata,
    Column("claim_id", String(64), primary_key=True),
    Column("message_id", String(255), nullable=False, unique=True),
    Column("customer_id", String(64), nullable=False),
    Column("text", Text, nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False),
    Column("status", String(12), nullable=False),
    Column("payment_id", ForeignKey("payments.payment_id"), unique=True),
    Column("decided_at", DateTime(timezone=True)),
    Column("note", Text),
)

# One row per downloaded billing export; ``target`` is the format ("tally" or "csv").
export_batches = Table(
    "export_batches",
    metadata,
    Column("batch_id", String(64), primary_key=True),
    Column("target", String(16), nullable=False, index=True),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("filters", Text, nullable=False),  # canonical JSON of the request filters
    Column("invoice_count", Integer, nullable=False),
    Column("amount_paise", BigInteger, nullable=False),
)

export_batch_invoices = Table(
    "export_batch_invoices",
    metadata,
    Column("batch_id", ForeignKey("export_batches.batch_id"), primary_key=True),
    Column("invoice_id", ForeignKey("invoices.invoice_id"), primary_key=True, index=True),
)

replenishment_drafts = Table(
    "replenishment_drafts",
    metadata,
    Column("draft_id", String(64), primary_key=True),
    Column("status", String(32), nullable=False, index=True),
    Column("data", Text, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=True),
)

owner_settings = Table(
    "owner_settings",
    metadata,
    Column("key", String(128), primary_key=True),
    Column("data", Text, nullable=False),
)

owner_approval_deliveries = Table(
    "owner_approval_deliveries",
    metadata,
    Column("message_id", String(255), primary_key=True),
    Column("order_id", String(64), nullable=False),
    Column("order_version", Integer, nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False, index=True),
)

twilio_reply_options = Table(
    "twilio_reply_options",
    metadata,
    Column("sender_id", String(32), primary_key=True),
    Column("last_number", BigInteger, nullable=False),
    Column("options", JSON, nullable=False),
)

demo_menu_sessions = Table(
    "demo_menu_sessions",
    metadata,
    Column("sender_id", String(32), primary_key=True),
    Column("data", JSON, nullable=False),
)
"""Where each WhatsApp number is in the buyer / seller demo menu (``app.demo_menu``), so a
restart or deploy does not drop it. Removed when the number leaves the demo."""

order_storefronts = Table(
    "order_storefronts",
    metadata,
    Column("order_id", String(32), primary_key=True),
    Column("storefront", String(32), nullable=False),
)
"""The demo storefront a guest's order was placed at (``app.storefronts``), set when the order
reaches the sellers. Orders without a row belong to the storefronts their lines fall in."""
