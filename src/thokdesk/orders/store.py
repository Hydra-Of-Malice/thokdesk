"""Persistence for orders, stock, idempotency keys, fingerprints and the audit log.

SQLAlchemy 2.x Core with portable SQL: the same code runs on SQLite (default, and in-memory for
tests) and PostgreSQL (``DATABASE_URL=postgresql+psycopg://...``, optional ``postgres`` extra).
Every public method runs in its own transaction.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from collections.abc import Callable, Collection, Sequence
from datetime import UTC, date, datetime, timedelta
from operator import or_
from typing import Any

from sqlalchemy import Connection, delete, exists, func, insert, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from thokdesk.domain import Catalogue, Customer, Invoice, Order, OrderStatus, ReasonCode, StockLevel
from thokdesk.domain.messages import Button, InboundMessage
from thokdesk.orders import audit, exports, ledger
from thokdesk.orders import stock as stock_ops
from thokdesk.orders.db import make_engine, utc_now
from thokdesk.orders.fingerprints import fingerprints_match
from thokdesk.orders.state_machine import (
    AWAITING_CUSTOMER,
    TERMINAL_STATUSES,
    can_transition,
    transition,
)
from thokdesk.orders.tables import (
    audit_log,
    demo_menu_sessions,
    fingerprints,
    inbox,
    invoices,
    master_records,
    metadata,
    order_storefronts,
    order_versions,
    orders,
    owner_approval_deliveries,
    owner_settings,
    processed_messages,
    replenishment_drafts,
    twilio_reply_options,
)
from thokdesk.orders.tables import stock as stock_table
from thokdesk.replenishment import DraftPurchaseOrder, POStateError, POStatus
from thokdesk.rules import CreditCheck, RulesPolicy, credit_check, ledger_summary

logger = logging.getLogger(__name__)

CREDIT_RECHECK_FAILED = "approval_credit_recheck_failed"
"""Audit event: the credit rules failed at approval, so the order was held, not invoiced."""
CREDIT_OVERRIDE_USED = "approval_credit_override_used"
"""Audit event: the credit rules failed at approval, but the owner had lifted the credit hold."""

_AUDIT_ATTEMPTS = 20
MAX_INBOX_ATTEMPTS = 3
"""A message whose processing raised this many times is parked as ``failed``."""


class StaleOrderVersion(RuntimeError):
    """Raised when saving an order whose version is not newer than the stored one.

    Saving the identical order again (same version, same content) is a no-op, not an error.
    """

    def __init__(self, order_id: str, version: int, stored_version: int | None) -> None:
        """Record which order and versions collided."""
        self.order_id = order_id
        self.version = version
        self.stored_version = stored_version
        super().__init__(
            f"order {order_id}: version {version} is stale (stored version {stored_version})"
        )


class Store:
    """The ThokDesk database. See ``src/thokdesk/orders/README.md`` for the schema."""

    def __init__(
        self,
        database_url: str,
        *,
        clock: Callable[[], datetime] = utc_now,
        duplicate_window: timedelta = timedelta(minutes=30),
        max_image_distance: int = 6,
    ) -> None:
        """Connect to ``database_url``; ``clock`` must return aware UTC datetimes.

        ``duplicate_window`` and ``max_image_distance`` control :meth:`record_fingerprint`.
        """
        self._engine = make_engine(database_url)
        self._now = clock
        self._duplicate_window = duplicate_window
        self._max_image_distance = max_image_distance

    def create_all(self) -> None:
        """Create any missing tables."""
        metadata.create_all(self._engine)

    def close(self) -> None:
        """Close all pooled connections."""
        self._engine.dispose()

    # Idempotency -----------------------------------------------------------------------------

    def claim_message(self, message_id: str) -> bool:
        """Claim an inbound message id. True the first time; False for any retry or duplicate.

        The unique key does the work, so concurrent webhook retries cannot both win.
        """
        try:
            with self._engine.begin() as conn:
                conn.execute(
                    insert(processed_messages).values(message_id=message_id, created_at=self._now())
                )
        except IntegrityError:
            logger.info("duplicate message %s ignored", message_id)
            return False
        return True

    # Durable inbox ---------------------------------------------------------------------------

    def enqueue_inbound(self, message: InboundMessage) -> bool:
        """Claim ``message``'s id and keep the message until it is processed, in one transaction.

        True the first time; False for a webhook retry or duplicate. A message stays ``pending``
        until :meth:`finish_inbound`, so a process that dies after acknowledging Meta can replay
        it on restart (:meth:`pending_inbound`).
        """
        now = self._now()
        try:
            with self._engine.begin() as conn:
                conn.execute(
                    insert(processed_messages).values(message_id=message.message_id, created_at=now)
                )
                conn.execute(
                    insert(inbox).values(
                        message_id=message.message_id,
                        sender_id=message.sender_id,
                        status="pending",
                        attempts=0,
                        data=message.model_dump_json(),
                        created_at=now,
                        updated_at=now,
                    )
                )
        except IntegrityError:
            logger.info("duplicate message %s ignored", message.message_id)
            return False
        return True

    def latest_whatsapp_inbound(self, sender_id: str, *, since: datetime) -> datetime | None:
        """The latest WhatsApp message timestamp for a sender within the supplied window."""
        query = select(inbox.c.data).where(
            inbox.c.sender_id == sender_id, inbox.c.created_at >= since
        )
        with self._engine.connect() as conn:
            messages = (
                InboundMessage.model_validate_json(raw) for raw in conn.execute(query).scalars()
            )
            return max(
                (
                    _as_utc(message.received_at)
                    for message in messages
                    if message.channel == "whatsapp" and _as_utc(message.received_at) >= since
                ),
                default=None,
            )

    def track_owner_approval_delivery(
        self, message_id: str, order_id: str, order_version: int, *, ttl: timedelta
    ) -> None:
        """Correlate a free-form owner card with a possible failed Meta delivery status."""
        table = owner_approval_deliveries
        now = self._now()
        with self._engine.begin() as conn:
            conn.execute(delete(table).where(table.c.expires_at <= now))
            conn.execute(
                insert(table).values(
                    message_id=message_id,
                    order_id=order_id,
                    order_version=order_version,
                    expires_at=now + ttl,
                )
            )

    def take_owner_approval_delivery(self, message_id: str) -> tuple[str, int] | None:
        """Claim an owner-card delivery correlation once, even across webhook retries."""
        table = owner_approval_deliveries
        key = table.c.message_id == message_id
        with self._engine.begin() as conn:
            row = conn.execute(
                select(table.c.order_id, table.c.order_version).where(
                    key, table.c.expires_at > self._now()
                )
            ).one_or_none()
            if row is None or conn.execute(delete(table).where(key)).rowcount != 1:
                return None
            return row.order_id, row.order_version

    def finish_inbound(self, message_id: str, *, error: str | None = None) -> None:
        """Mark an inbox message ``done``, or count a failed attempt (``failed`` after
        ``MAX_INBOX_ATTEMPTS``; otherwise it stays ``pending`` for the next replay)."""
        with self._engine.begin() as conn:
            row = conn.execute(
                select(inbox.c.attempts).where(inbox.c.message_id == message_id).with_for_update()
            ).first()
            if row is None:
                return
            attempts = row.attempts + 1
            if error is None:
                status = "done"
            else:
                status = "failed" if attempts >= MAX_INBOX_ATTEMPTS else "pending"
            conn.execute(
                update(inbox)
                .where(inbox.c.message_id == message_id)
                .values(status=status, attempts=attempts, error=error, updated_at=self._now())
            )

    def pending_inbound(self, limit: int = 500) -> list[InboundMessage]:
        """Inbox messages not yet processed, oldest first (replayed at startup)."""
        query = (
            select(inbox.c.data)
            .where(inbox.c.status == "pending")
            .order_by(inbox.c.created_at, inbox.c.message_id)
            .limit(limit)
        )
        with self._engine.connect() as conn:
            return [InboundMessage.model_validate_json(d) for d in conn.execute(query).scalars()]

    def inbox_counts(self) -> dict[str, int]:
        """Inbox messages per status (``pending``, ``done``, ``failed``)."""
        query = select(inbox.c.status, func.count()).group_by(inbox.c.status)
        with self._engine.connect() as conn:
            counts = {status: int(n) for status, n in conn.execute(query)}
        return {key: counts.get(key, 0) for key in ("pending", "done", "failed")}

    def failed_inbound(self, limit: int = 20) -> list[dict[str, Any]]:
        """Messages that failed ``MAX_INBOX_ATTEMPTS`` times, newest first, with the error."""
        query = (
            select(inbox.c.message_id, inbox.c.sender_id, inbox.c.error, inbox.c.updated_at)
            .where(inbox.c.status == "failed")
            .order_by(inbox.c.updated_at.desc())
            .limit(limit)
        )
        with self._engine.connect() as conn:
            return [dict(row._mapping) for row in conn.execute(query)]

    def order_counts(self) -> dict[str, int]:
        """Number of orders per status value."""
        query = select(orders.c.status, func.count()).group_by(orders.c.status)
        with self._engine.connect() as conn:
            return {status: int(n) for status, n in conn.execute(query)}

    # Orders ----------------------------------------------------------------------------------

    def save_order(self, order: Order) -> None:
        """Insert or update ``order`` and append its version to ``order_versions``.

        A newer version replaces the stored one; the identical version is a no-op; anything else
        raises :class:`StaleOrderVersion` (optimistic concurrency: bump the version through
        ``orders.transition`` before saving a change).
        """
        if order.status is OrderStatus.CANCELLED:
            self._write_change(lambda conn: self._save_order(conn, order))
            return
        for attempt in range(2):
            try:
                with self._engine.begin() as conn:
                    self._save_order(conn, order)
                return
            except IntegrityError as err:  # a concurrent writer saved the same order first
                if attempt:
                    raise StaleOrderVersion(order.order_id, order.version, None) from err

    def _save_order(self, conn: Connection, order: Order, *, strict: bool = False) -> None:
        """Write ``order``; with ``strict`` the identical stored version is stale, not a no-op."""
        data = order.model_dump_json()
        current = conn.execute(
            select(orders.c.version, orders.c.data, orders.c.status)
            .where(orders.c.order_id == order.order_id)
            .with_for_update()
        ).first()
        values = {
            "customer_id": order.customer_id,
            "status": order.status.value,
            "version": order.version,
            "data": data,
            "updated_at": order.updated_at,
        }
        if current is None:
            conn.execute(
                insert(orders).values(
                    order_id=order.order_id, created_at=order.created_at, **values
                )
            )
        elif order.version > current.version:
            result = conn.execute(
                update(orders)
                .where(orders.c.order_id == order.order_id, orders.c.version == current.version)
                .values(**values)
            )
            if result.rowcount != 1:
                raise StaleOrderVersion(order.order_id, order.version, current.version)
        elif order.version == current.version and data == current.data and not strict:
            return
        else:
            raise StaleOrderVersion(order.order_id, order.version, current.version)
        if (
            current is not None
            and current.status == OrderStatus.APPROVED.value
            and order.status is OrderStatus.CANCELLED
        ):
            at = self._now()
            stock_ops.release(conn, order.order_id)
            ledger.void_invoice(conn, order, at)
            audit.append_entry(
                conn,
                "order_cancelled",
                {"status": order.status, "version": order.version},
                order.order_id,
                at,
            )
        conn.execute(
            insert(order_versions).values(
                order_id=order.order_id,
                version=order.version,
                status=order.status.value,
                data=data,
                recorded_at=self._now(),
            )
        )

    def get_order(self, order_id: str) -> Order | None:
        """The latest saved version of ``order_id``, or None."""
        with self._engine.connect() as conn:
            data = conn.execute(select(orders.c.data).where(orders.c.order_id == order_id)).scalar()
        return Order.model_validate_json(data) if data is not None else None

    def order_history(self, order_id: str) -> list[Order]:
        """Every saved version of ``order_id``, oldest first."""
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(order_versions.c.data)
                .where(order_versions.c.order_id == order_id)
                .order_by(order_versions.c.version)
            ).scalars()
            return [Order.model_validate_json(data) for data in rows]

    def open_orders_for(self, customer_id: str) -> list[Order]:
        """The customer's orders that are not rejected, cancelled or expired, oldest first."""
        query = (
            select(orders.c.data)
            .where(
                orders.c.customer_id == customer_id,
                orders.c.status.not_in([s.value for s in TERMINAL_STATUSES]),
            )
            .order_by(orders.c.created_at, orders.c.order_id)
        )
        return self._load_orders(query)

    def list_orders(
        self,
        status: OrderStatus | None = None,
        limit: int | None = 100,
        *,
        offset: int = 0,
        customer_id: str | None = None,
        statuses: Collection[OrderStatus] | None = None,
    ) -> list[Order]:
        """Orders, most recently updated first, optionally only those in ``status`` (or any of
        ``statuses``) and of ``customer_id``. Use ``offset`` to page and ``limit=None`` to
        read all matches."""
        query = select(orders.c.data).order_by(orders.c.updated_at.desc(), orders.c.order_id)
        query = _order_filters(query, status, customer_id, statuses)
        return self._load_orders(query.limit(limit).offset(offset))

    def count_orders(
        self,
        status: OrderStatus | None = None,
        *,
        customer_id: str | None = None,
        statuses: Collection[OrderStatus] | None = None,
    ) -> int:
        """How many orders :meth:`list_orders` would return with no limit."""
        query = _order_filters(
            select(func.count()).select_from(orders), status, customer_id, statuses
        )
        with self._engine.connect() as conn:
            return int(conn.execute(query).scalar_one())

    def _load_orders(self, query: Any) -> list[Order]:
        with self._engine.connect() as conn:
            return [Order.model_validate_json(data) for data in conn.execute(query).scalars()]

    def expire_stale(
        self,
        *,
        now: datetime | None = None,
        older_than: timedelta,
        statuses: Collection[OrderStatus] = AWAITING_CUSTOMER,
    ) -> list[str]:
        """Expire orders the shop left waiting; returns their ids, longest-waiting first.

        An order expires when it is in one of ``statuses`` (default: waiting for the shop's
        answer or read-back confirmation) and was last updated ``older_than`` or more before
        ``now`` (default: the store clock). In one transaction per order it moves to EXPIRED
        (``version`` + 1, so its buttons go stale), gives back its stock reservation and gets an
        ``order_expired`` audit entry. An order that changed after it was listed is left alone,
        so a tap racing the sweep wins or loses cleanly. Safe to run often and from several
        workers.

        Raises:
            ValueError: ``older_than`` is not positive, or a status cannot move to EXPIRED.
        """
        if older_than <= timedelta(0):
            raise ValueError("older_than must be positive")
        waiting = frozenset(statuses)
        for status in waiting:
            if not can_transition(status, OrderStatus.EXPIRED):
                raise ValueError(f"orders in {status} cannot expire")
        at = _as_utc(now or self._now())
        cutoff = at - older_than
        query = select(orders.c.data).where(orders.c.status.in_(sorted(s.value for s in waiting)))
        # Compared in Python on the order's own aware timestamp, so every backend agrees.
        stale = [o for o in self._load_orders(query) if _as_utc(o.updated_at) <= cutoff]
        stale.sort(key=lambda o: (_as_utc(o.updated_at), o.order_id))
        return [o.order_id for o in stale if self._expire(o, at, older_than)]

    def _expire(self, order: Order, at: datetime, older_than: timedelta) -> bool:
        """Expire ``order`` if it is still the stored version; False if it changed meanwhile."""
        expired = transition(order, OrderStatus.EXPIRED, at=at)
        payload = {
            "status": expired.status,
            "version": expired.version,
            "from_status": order.status,
            "idle_seconds": int((at - _as_utc(order.updated_at)).total_seconds()),
            "older_than_seconds": int(older_than.total_seconds()),
        }
        for _ in range(_AUDIT_ATTEMPTS):
            try:
                with self._engine.begin() as conn:
                    self._save_order(conn, expired, strict=True)
                    released = stock_ops.reservations(conn, order.order_id)
                    stock_ops.release(conn, order.order_id)
                    audit.append_entry(
                        conn,
                        "order_expired",
                        {**payload, "released": released},
                        order.order_id,
                        at,
                    )
                return True
            except StaleOrderVersion:
                return False
            except IntegrityError:  # a concurrent writer: the audit head or this order moved
                continue
        raise RuntimeError(f"could not expire order {order.order_id}: too much contention")

    # Twilio reply options --------------------------------------------------------------------

    def allocate_twilio_reply_numbers(self, sender_id: str, count: int) -> int:
        """Reserve a consecutive range of reply numbers and return the first number."""
        if count < 1:
            raise ValueError("at least one reply number is required")
        table = twilio_reply_options
        key = table.c.sender_id == sender_id
        for attempt in range(2):
            try:
                with self._engine.begin() as conn:
                    last_number = conn.execute(
                        update(table)
                        .where(key)
                        .values(last_number=table.c.last_number + count)
                        .returning(table.c.last_number)
                    ).scalar_one_or_none()
                    if last_number is not None:
                        return last_number - count + 1
                    conn.execute(
                        insert(table).values(sender_id=sender_id, last_number=count, options={})
                    )
                    return 1
            except IntegrityError:
                if attempt:
                    raise
                # A concurrent PostgreSQL transaction allocated the sender's first numbers.
        raise AssertionError("Twilio reply number allocation attempts exhausted")

    def remember_twilio_options(
        self, sender_id: str, first_number: int, buttons: Sequence[Button], *, ttl: timedelta
    ) -> None:
        """Make a sent menu usable and discard expired options when writing new ones."""
        table = twilio_reply_options
        key = table.c.sender_id == sender_id
        now = self._now()
        expires_at = (now + ttl).isoformat()
        with self._engine.begin() as conn:
            if conn.dialect.name == "sqlite":
                conn.execute(update(table).where(key).values(options=table.c.options))
            stored = conn.execute(select(table.c.options).where(key).with_for_update()).scalar_one()
            choices = {
                number: option
                for number, option in stored.items()
                if datetime.fromisoformat(option[2]) > now
            }
            choices.update(
                {
                    str(number): (button.title, button.id, expires_at)
                    for number, button in enumerate(buttons, first_number)
                }
            )
            conn.execute(update(table).where(key).values(options=choices))

    def twilio_options(self, sender_id: str) -> dict[str, tuple[Button, datetime]] | None:
        """Read numbered choices with their expiries, or None for a sender with no menus."""
        table = twilio_reply_options
        with self._engine.connect() as conn:
            stored = conn.execute(
                select(table.c.options).where(table.c.sender_id == sender_id)
            ).scalar_one_or_none()
        if stored is None:
            return None
        return {
            number: (Button(title=title, id=payload), datetime.fromisoformat(expires_at))
            for number, (title, payload, expires_at) in stored.items()
        }

    # Demo menu sessions (not audited: menu position only) ----------------------------------

    def menu_sessions(self) -> dict[str, dict[str, Any]]:
        """Every stored demo menu session, keyed by WhatsApp number."""
        table = demo_menu_sessions
        with self._engine.connect() as conn:
            return {row.sender_id: row.data for row in conn.execute(select(table))}

    def put_menu_session(self, sender_id: str, data: dict[str, Any]) -> None:
        """Insert or replace one number's demo menu session."""
        table = demo_menu_sessions
        for attempt in range(2):
            try:
                with self._engine.begin() as conn:
                    result = conn.execute(
                        update(table).where(table.c.sender_id == sender_id).values(data=data)
                    )
                    if result.rowcount == 0:
                        conn.execute(insert(table).values(sender_id=sender_id, data=data))
                return
            except IntegrityError:  # a concurrent insert of the same number
                if attempt:
                    raise

    def delete_menu_session(self, sender_id: str) -> None:
        table = demo_menu_sessions
        with self._engine.begin() as conn:
            conn.execute(delete(table).where(table.c.sender_id == sender_id))

    # Order storefronts (not audited: a label for the demo menu) -------------------------------

    def set_order_storefront(self, order_id: str, key: str) -> None:
        """Record the storefront an order was placed at (insert or update)."""
        table = order_storefronts
        for attempt in range(2):
            try:
                with self._engine.begin() as conn:
                    result = conn.execute(
                        update(table).where(table.c.order_id == order_id).values(storefront=key)
                    )
                    if result.rowcount == 0:
                        conn.execute(insert(table).values(order_id=order_id, storefront=key))
                return
            except IntegrityError:  # a concurrent insert of the same order
                if attempt:
                    raise

    def order_storefront(self, order_id: str) -> str | None:
        """The storefront recorded for one order, or ``None``."""
        table = order_storefronts
        with self._engine.connect() as conn:
            return conn.execute(
                select(table.c.storefront).where(table.c.order_id == order_id)
            ).scalar_one_or_none()

    def order_storefronts(self, order_ids: list[str]) -> dict[str, str]:
        """Recorded storefronts for ``order_ids`` (orders with none are absent)."""
        if not order_ids:
            return {}
        table = order_storefronts
        found: dict[str, str] = {}
        with self._engine.connect() as conn:
            for start in range(0, len(order_ids), 500):
                chunk = order_ids[start : start + 500]
                for row in conn.execute(select(table).where(table.c.order_id.in_(chunk))):
                    found[row.order_id] = row.storefront
        return found

    # Owner-maintained master data -----------------------------------------------------------

    def put_master(
        self,
        kind: str,
        key: str,
        data: dict[str, Any],
        *,
        audit_event: str,
        audit_payload: dict[str, Any],
    ) -> None:
        """Insert or replace one master record and audit the change, in one transaction."""
        now = self._now()
        values = {"data": json.dumps(data, ensure_ascii=False, sort_keys=True), "updated_at": now}
        for _ in range(_AUDIT_ATTEMPTS):
            try:
                with self._engine.begin() as conn:
                    result = conn.execute(
                        update(master_records)
                        .where(master_records.c.kind == kind, master_records.c.key == key)
                        .values(**values)
                    )
                    if result.rowcount == 0:
                        conn.execute(insert(master_records).values(kind=kind, key=key, **values))
                    audit.append_entry(conn, audit_event, audit_payload, None, now)
                return
            except IntegrityError:  # the audit head moved, or a concurrent insert of the key
                continue
        raise RuntimeError(f"could not save {kind} {key}: too much contention")

    def delete_master(
        self, kind: str, key: str, *, audit_event: str, audit_payload: dict[str, Any]
    ) -> bool:
        """Delete one master record (audited). False if it did not exist."""
        now = self._now()
        for _ in range(_AUDIT_ATTEMPTS):
            try:
                with self._engine.begin() as conn:
                    result = conn.execute(
                        delete(master_records).where(
                            master_records.c.kind == kind, master_records.c.key == key
                        )
                    )
                    if result.rowcount == 0:
                        return False
                    audit.append_entry(conn, audit_event, audit_payload, None, now)
                return True
            except IntegrityError:
                continue
        raise RuntimeError(f"could not delete {kind} {key}: too much contention")

    def master(self, kind: str) -> dict[str, dict[str, Any]]:
        """All master records of ``kind``, keyed by their key."""
        query = select(master_records.c.key, master_records.c.data).where(
            master_records.c.kind == kind
        )
        with self._engine.connect() as conn:
            return {row.key: json.loads(row.data) for row in conn.execute(query)}

    # Fulfilment and ledger -------------------------------------------------------------------

    def _write_change[T](self, operation: Callable[[Connection], T]) -> T:
        # SQLite needs the writer lock before any reads. On PostgreSQL SERIALIZABLE prevents
        # concurrent deposits and invoices from missing each other or spending the same credit.
        for attempt in range(_AUDIT_ATTEMPTS):
            try:
                with self._engine.connect() as conn:
                    sqlite = conn.dialect.name == "sqlite"
                    if not sqlite:
                        conn = conn.execution_options(isolation_level="SERIALIZABLE")
                    with conn.begin():
                        if sqlite:
                            conn.exec_driver_sql("BEGIN IMMEDIATE")
                        return operation(conn)
            except DBAPIError as err:
                sqlstate = getattr(err.orig, "sqlstate", None)
                sqlite_code = getattr(err.orig, "sqlite_errorname", None)
                retryable = sqlstate in {"23505", "40001", "40P01"} or sqlite_code == "SQLITE_BUSY"
                if not retryable or attempt == _AUDIT_ATTEMPTS - 1:
                    raise
        raise AssertionError("transaction retry loop exhausted")

    def _checked_order(
        self, conn: Connection, order_id: str, expected_version: int | None
    ) -> Order:
        data = conn.scalar(
            select(orders.c.data).where(orders.c.order_id == order_id).with_for_update()
        )
        if data is None:
            raise LookupError(f"order {order_id} not found")
        order = Order.model_validate_json(data)
        if expected_version is not None and expected_version != order.version:
            raise StaleOrderVersion(order_id, expected_version, order.version)
        return order

    def approve_order(
        self,
        order: Order,
        customer: Customer,
        catalogue: Catalogue,
        today: date,
        *,
        channel: str,
        policy: RulesPolicy | None = None,
        owner_credit_override: bool = False,
    ) -> Order:
        """Commit approval, its stock reservation, and the new invoice in one transaction.

        The credit rules (``rules.credit_check``, the code the draft decision used) run again
        first, inside the same transaction, on the shop's open invoices as they are now. The
        draft was checked against the balance of its own day; another order of the shop may
        have been invoiced since. If the rules now fail, nothing is invoiced: the order moves to
        HELD with the credit reason codes, its stock reservation is released and a
        ``CREDIT_RECHECK_FAILED`` entry records the figures. The held order is returned, so
        callers must check its status. ``owner_credit_override`` (pass it only from a recorded
        owner decision) lets the approval through anyway and records ``CREDIT_OVERRIDE_USED``.
        """
        rules_policy = policy or RulesPolicy()

        def approve(conn: Connection) -> Order:
            current = self._checked_order(conn, order.order_id, order.version)
            approved = transition(
                current, OrderStatus.APPROVED, reason=ReasonCode.OWNER_APPROVED, at=self._now()
            )
            open_invoices = ledger.read_invoices(
                conn, customer_id=customer.customer_id, status="open"
            )
            check = credit_check(
                customer,
                ledger_summary(customer, list(open_invoices), today),
                current.subtotal_paise,
                rules_policy,
            )
            if not check.passed and not owner_credit_override:
                return self._hold_for_credit(conn, current, check, channel)
            if not check.passed:
                audit.append_entry(
                    conn,
                    CREDIT_OVERRIDE_USED,
                    {
                        **_credit_payload(check),
                        "reason": ReasonCode.OWNER_CREDIT_OVERRIDE,
                        "via": channel,
                    },
                    order.order_id,
                    approved.updated_at,
                )
            wanted = stock_ops.wanted_pieces(approved)
            reserved = stock_ops.reservations(conn, order.order_id)
            if not reserved:
                reserved = stock_ops.reserve(conn, order.order_id, wanted, approved.updated_at)
            if reserved != wanted:
                raise ledger.LedgerConflict(
                    f"stock reservation does not match order {order.order_id}"
                )
            self._save_order(conn, approved, strict=True)
            audit.append_entry(
                conn,
                "owner_approved",
                {
                    "status": approved.status,
                    "version": approved.version,
                    "reason": ReasonCode.OWNER_APPROVED,
                    "via": channel,
                },
                order.order_id,
                approved.updated_at,
            )
            ledger.issue_invoice(conn, approved, customer, catalogue, today, approved.updated_at)
            return approved

        return self._write_change(approve)

    def _hold_for_credit(
        self, conn: Connection, current: Order, check: CreditCheck, channel: str
    ) -> Order:
        """Move an order whose approval failed the credit recheck to HELD (no invoice).

        A held order keeps no stock, as on a hold at draft time; lifting the hold decides the
        order again and reserves afresh.
        """
        held = transition(current, OrderStatus.HELD, at=self._now())
        codes = list(dict.fromkeys([*held.reason_codes, *check.reasons]))
        held = held.model_copy(update={"reason_codes": codes})
        released = stock_ops.reservations(conn, current.order_id)
        stock_ops.release(conn, current.order_id)
        self._save_order(conn, held, strict=True)
        audit.append_entry(
            conn,
            CREDIT_RECHECK_FAILED,
            {
                **_credit_payload(check),
                "status": held.status,
                "version": held.version,
                "from_status": current.status,
                "via": channel,
                "released": released,
            },
            current.order_id,
            held.updated_at,
        )
        return held

    def dispatch_order(self, order_id: str, *, expected_version: int | None = None) -> Order:
        """Move an approved order to dispatched and consume its reserved pieces exactly once."""
        return self._fulfil(order_id, OrderStatus.DISPATCHED, expected_version)

    def deliver_order(self, order_id: str, *, expected_version: int | None = None) -> Order:
        """Mark a dispatched order delivered."""
        return self._fulfil(order_id, OrderStatus.DELIVERED, expected_version)

    def _fulfil(self, order_id: str, target: OrderStatus, expected_version: int | None) -> Order:
        def fulfil(conn: Connection) -> Order:
            order = self._checked_order(conn, order_id, expected_version)
            moved = transition(order, target, at=self._now())
            self._save_order(conn, moved, strict=True)
            payload = {
                "status": moved.status,
                "version": moved.version,
                "from_status": order.status,
            }
            if target is OrderStatus.DISPATCHED:
                payload["consumed"] = stock_ops.consume(conn, order)
            audit.append_entry(conn, f"order_{target.value}", payload, order_id, moved.updated_at)
            return moved

        return self._write_change(fulfil)

    def initialize_ledger(
        self, seed: list[Invoice], customers: list[Customer], catalogue: Catalogue, today: date
    ) -> None:
        """Import opening balances and invoice orders approved before the ledger existed."""
        by_customer = {c.customer_id: c for c in customers}

        def initialize(conn: Connection) -> None:
            at = self._now()
            ledger.seed_invoices(conn, seed, at)
            missing = conn.scalars(
                select(orders.c.data)
                .outerjoin(invoices, invoices.c.order_id == orders.c.order_id)
                .where(
                    orders.c.status == OrderStatus.APPROVED.value, invoices.c.invoice_id.is_(None)
                )
                .order_by(orders.c.updated_at, orders.c.order_id)
            ).all()
            for data in missing:
                order = Order.model_validate_json(data)
                customer = by_customer.get(order.customer_id)
                if customer is None:
                    logger.warning(
                        "no invoice backfill for %s: customer %s is not in the seed",
                        order.order_id,
                        order.customer_id,
                    )
                    continue
                ledger.issue_invoice(conn, order, customer, catalogue, today, at)

        self._write_change(initialize)

    def list_invoices(
        self, *, customer_id: str | None = None, status: ledger.InvoiceStatus | None = None
    ) -> list[ledger.TaxInvoice]:
        """List stored invoices, optionally filtered by shop and collection status."""
        with self._engine.connect() as conn:
            return ledger.read_invoices(conn, customer_id=customer_id, status=status)

    def get_invoice(self, invoice_id: str) -> ledger.TaxInvoice | None:
        """Read one invoice including its GST lines and current balance."""
        with self._engine.connect() as conn:
            rows = ledger.read_invoices(conn, invoice_id=invoice_id)
            return rows[0] if rows else None

    def record_payment(self, customer_id: str, receipt: ledger.Receipt) -> ledger.Payment:
        """Record a verified payment and apply it to the shop's open invoices."""
        return self._write_change(
            lambda conn: ledger.record_payment(conn, customer_id, receipt, self._now())
        )

    def list_payments(self, customer_id: str | None = None) -> list[ledger.Payment]:
        """List recorded payments and their allocations, optionally for one shop."""
        with self._engine.connect() as conn:
            return ledger.read_payments(conn, customer_id)

    def record_payment_claim(
        self, customer_id: str, message_id: str, text: str, received_at: datetime
    ) -> bool:
        """Save an unverified claim once per inbound message."""
        return self._write_change(
            lambda conn: ledger.record_claim(
                conn,
                customer_id,
                message_id,
                text,
                received_at,
                self._now(),
            )
        )

    def list_payment_claims(self) -> list[ledger.PaymentClaim]:
        """List the newest payment claims first, including previous owner decisions."""
        with self._engine.connect() as conn:
            return ledger.read_claims(conn)

    def confirm_payment_claim(self, claim_id: str, receipt: ledger.Receipt) -> ledger.PaymentClaim:
        """Confirm a pending claim and post its payment atomically."""
        return self._write_change(
            lambda conn: ledger.resolve_claim(conn, claim_id, self._now(), receipt=receipt)
        )

    def reject_payment_claim(self, claim_id: str, note: str | None = None) -> ledger.PaymentClaim:
        """Reject a pending claim, leaving the ledger balance as it was."""
        return self._write_change(
            lambda conn: ledger.resolve_claim(conn, claim_id, self._now(), note=note)
        )

    def export_invoices(
        self, target: exports.ExportTarget, filters: exports.ExportFilters
    ) -> exports.ExportBatch:
        """Pick the invoices for a billing export and record the batch, in one transaction.

        Without ``include_exported`` an invoice goes to each target once, so concurrent or
        repeated exports never hand the same invoice to the billing software twice.
        """
        return self._write_change(
            lambda conn: exports.record_export(conn, target, filters, self._now())
        )

    def export_status(self, *, limit: int = 10) -> dict[str, Any]:
        """Recent export batches, invoices still to export, and exported invoices voided since."""
        with self._engine.connect() as conn:
            return exports.read_status(conn, limit=limit)

    # Replenishment ---------------------------------------------------------------------------

    def save_replenishment_draft(self, draft: DraftPurchaseOrder) -> None:
        """Save a new PO proposal and audit its creation in the same transaction."""
        if draft.status not in (POStatus.DRAFT, POStatus.AWAITING_APPROVAL):
            raise POStateError("a new PO must start as a draft")
        with self._engine.begin() as conn:
            now = self._now()
            conn.execute(
                insert(replenishment_drafts).values(
                    draft_id=draft.po_draft_id,
                    status=draft.status,
                    data=draft.model_dump_json(),
                    created_at=now,
                )
            )
            audit.append_transaction_entry(
                conn,
                "replenishment_created",
                {
                    "status": draft.status,
                    "supplier_id": draft.supplier_id,
                    "cases": draft.total_cases,
                },
                draft.po_draft_id,
                now,
            )

    def get_replenishment_draft(
        self, draft_id: str
    ) -> tuple[DraftPurchaseOrder, datetime | None] | None:
        """Load a draft and its receipt timestamp, if it exists."""
        with self._engine.connect() as conn:
            return self._get_replenishment_draft(conn, draft_id)

    def _get_replenishment_draft(
        self, conn: Connection, draft_id: str
    ) -> tuple[DraftPurchaseOrder, datetime | None] | None:
        table = replenishment_drafts
        row = conn.execute(
            select(table.c.data, table.c.received_at).where(table.c.draft_id == draft_id)
        ).one_or_none()
        if row is None:
            return None
        return DraftPurchaseOrder.model_validate_json(row.data), (
            _as_utc(row.received_at) if row.received_at is not None else None
        )

    def list_replenishment_drafts(
        self, limit: int, offset: int
    ) -> tuple[list[tuple[DraftPurchaseOrder, datetime | None]], int]:
        """List saved drafts, newest first, and return the total for pagination."""
        table = replenishment_drafts
        query = (
            select(table.c.data, table.c.received_at)
            .order_by(table.c.created_at.desc(), table.c.draft_id)
            .limit(limit)
            .offset(offset)
        )
        with self._engine.connect() as conn:
            total = conn.execute(select(func.count()).select_from(table)).scalar_one()
            items = [
                (
                    DraftPurchaseOrder.model_validate_json(data),
                    _as_utc(received_at) if received_at is not None else None,
                )
                for data, received_at in conn.execute(query)
            ]
        return items, total

    def replenishment_on_order(self) -> dict[str, int]:
        """Pieces on approved POs that have yet to be received."""
        table = replenishment_drafts
        with self._engine.connect() as conn:
            data = conn.execute(
                select(table.c.data).where(
                    table.c.status == POStatus.APPROVED, table.c.received_at.is_(None)
                )
            ).scalars()
            pieces: Counter[str] = Counter()
            for raw in data:
                for line in DraftPurchaseOrder.model_validate_json(raw).lines:
                    pieces[line.sku_id] += line.pieces
        return dict(pieces)

    def decide_replenishment_draft(
        self, draft_id: str, *, approve: bool, actor: str, note: str | None = None
    ) -> DraftPurchaseOrder | None:
        """Apply the module's approval rules and audit the decision atomically."""
        table = replenishment_drafts
        with self._engine.begin() as conn:
            record = self._get_replenishment_draft(conn, draft_id)
            if record is None:
                return None
            draft, _ = record
            now = self._now()
            decide = draft.approve if approve else draft.reject
            decided = decide(actor, at=now, note=note)
            result = conn.execute(
                update(table)
                .where(table.c.draft_id == draft_id, table.c.status == draft.status)
                .values(status=decided.status, data=decided.model_dump_json())
            )
            if result.rowcount != 1:
                raise POStateError("the draft was already decided")
            audit.append_transaction_entry(
                conn,
                "replenishment_approved" if approve else "replenishment_rejected",
                {"old": draft.status, "new": decided.status, "actor": actor, "note": note},
                draft_id,
                now,
            )
            return decided

    def receive_replenishment_draft(
        self, draft_id: str, *, actor: str
    ) -> tuple[DraftPurchaseOrder, datetime] | None:
        """Receive all approved lines once, atomically posting stock and the receipt audit."""
        table = replenishment_drafts
        now = self._now()
        with self._engine.begin() as conn:
            result = conn.execute(
                update(table)
                .where(
                    table.c.draft_id == draft_id,
                    table.c.status == POStatus.APPROVED,
                    table.c.received_at.is_(None),
                )
                .values(received_at=now)
            )
            record = self._get_replenishment_draft(conn, draft_id)
            if record is None:
                return None
            draft, received_at = record
            if draft.status is not POStatus.APPROVED:
                raise POStateError("only an approved PO can be received")
            if result.rowcount == 0 and received_at is not None:
                return draft, received_at
            pieces: Counter[str] = Counter()
            for line in draft.lines:
                pieces[line.sku_id] += line.pieces
            stock_ops.add_received(conn, dict(pieces))
            audit.append_transaction_entry(
                conn,
                "replenishment_received",
                {"actor": actor, "pieces": dict(pieces)},
                draft_id,
                now,
            )
            return draft, now

    # Owner settings --------------------------------------------------------------------------

    def settings_snapshot(self) -> dict[str, dict[str, Any]]:
        """Read the saved key-value overrides for startup."""
        with self._engine.connect() as conn:
            return {key: json.loads(data) for key, data in conn.execute(select(owner_settings))}

    def update_setting(
        self,
        key: str,
        default: dict[str, Any],
        changes: dict[str, Any],
        *,
        merge: Callable[[dict[str, Any], dict[str, Any]], dict[str, Any]] = or_,
    ) -> dict[str, Any]:
        """Save only overrides, auditing the effective values before and after the change."""
        table = owner_settings
        row = table.c.key == key
        for attempt in range(2):
            try:
                with self._engine.begin() as conn:
                    if conn.dialect.name == "sqlite":
                        # Get the write lock before reading on SQLite.
                        conn.execute(update(table).where(row).values(data=table.c.data))
                    stored = conn.execute(
                        select(table.c.data).where(row).with_for_update()
                    ).scalar_one_or_none()
                    previous = json.loads(stored) if stored is not None else {}
                    overrides = merge(previous, changes)
                    old, new = merge(default, previous), merge(default, overrides)
                    if overrides == previous:
                        return new
                    data = audit.canonical_json(overrides)
                    if stored is None:
                        conn.execute(insert(table).values(key=key, data=data))
                    else:
                        conn.execute(update(table).where(row).values(data=data))
                    audit.append_transaction_entry(
                        conn,
                        "owner_setting_changed",
                        {"key": key, "old": old, "new": new},
                        None,
                        self._now(),
                    )
                    return new
            except IntegrityError:
                if attempt:
                    raise
                # A PostgreSQL writer may have inserted the first value for this key.
        raise AssertionError("setting update attempts exhausted")

    # Stock -----------------------------------------------------------------------------------

    def adjust_stock(
        self,
        sku_id: str,
        *,
        delta_pieces: int | None = None,
        set_on_hand: int | None = None,
        reason: str,
        actor: str,
    ) -> StockLevel:
        """Change one SKU's on-hand pieces by ``delta_pieces`` or to ``set_on_hand`` (exactly
        one), with a ``stock_adjusted`` audit entry, in one transaction.

        Raises:
            ValueError: both or neither change given, or the result would be negative or below
                the pieces already reserved for open orders.
        """
        if (delta_pieces is None) == (set_on_hand is None):
            raise ValueError("give exactly one of delta_pieces or set_on_hand")
        for _ in range(_AUDIT_ATTEMPTS):
            try:
                with self._engine.begin() as conn:
                    row = conn.execute(
                        select(stock_table.c.on_hand, stock_table.c.reserved)
                        .where(stock_table.c.sku_id == sku_id)
                        .with_for_update()
                    ).first()
                    before, reserved = (row.on_hand, row.reserved) if row else (0, 0)
                    after = before + delta_pieces if delta_pieces is not None else set_on_hand
                    assert after is not None
                    if after < 0:
                        raise ValueError("stock cannot go below zero")
                    if after < reserved:
                        raise ValueError(
                            f"{reserved} pieces are reserved for open orders; "
                            f"on hand cannot drop to {after}"
                        )
                    if row is None:
                        conn.execute(
                            insert(stock_table).values(sku_id=sku_id, on_hand=after, reserved=0)
                        )
                    else:
                        conn.execute(
                            update(stock_table)
                            .where(stock_table.c.sku_id == sku_id)
                            .values(on_hand=after)
                        )
                    audit.append_entry(
                        conn,
                        "stock_adjusted",
                        {
                            "sku_id": sku_id,
                            "before": before,
                            "after": after,
                            "reserved": reserved,
                            "reason": reason,
                            "actor": actor,
                        },
                        None,
                        self._now(),
                    )
                return StockLevel(sku_id=sku_id, on_hand_pieces=after, reserved_pieces=reserved)
            except IntegrityError:
                continue
        raise RuntimeError(f"could not adjust stock of {sku_id}: too much contention")

    def seed_stock(self, levels: list[StockLevel]) -> None:
        """Set absolute stock levels (insert or overwrite), e.g. from the warehouse sync."""
        with self._engine.begin() as conn:
            stock_ops.seed(conn, levels)

    def stock_snapshot(self) -> dict[str, StockLevel]:
        """Current on-hand and reserved pieces per SKU."""
        with self._engine.connect() as conn:
            return stock_ops.snapshot(conn)

    def reserve_stock(self, order: Order) -> dict[str, int]:
        """Atomically reserve stock for the order's OK and part-filled lines.

        Returns the pieces reserved per SKU, which can be less than wanted if another order took
        the stock first (never more than is available). Idempotent per order: a second call
        returns the first call's result without reserving again. To re-reserve after the order
        changed, call :meth:`release_stock` first.
        """
        wanted = stock_ops.wanted_pieces(order)
        try:
            with self._engine.begin() as conn:
                existing = stock_ops.reservations(conn, order.order_id)
                if existing:
                    return existing
                return stock_ops.reserve(conn, order.order_id, wanted, self._now())
        except IntegrityError:  # a concurrent call for the same order reserved first
            with self._engine.connect() as conn:
                return stock_ops.reservations(conn, order.order_id)

    def release_stock(self, order: Order) -> None:
        """Release everything reserved for the order. Safe to call more than once."""
        with self._engine.begin() as conn:
            stock_ops.release(conn, order.order_id)

    # Audit -----------------------------------------------------------------------------------

    def append_audit(
        self, event: str, payload: dict[str, Any], *, order_id: str | None = None
    ) -> str:
        """Append a hash-chained audit entry; returns its hash (the new head of the chain).

        ``payload`` may hold anything pydantic can serialise (models, enums, dates, Decimals).
        """
        for _ in range(_AUDIT_ATTEMPTS):
            try:
                with self._engine.begin() as conn:
                    return audit.append_entry(conn, event, payload, order_id, self._now())
            except IntegrityError:  # another writer extended the chain first; retry on top
                continue
        raise RuntimeError("could not append to the audit log: too much contention")

    def audit_log(self, order_id: str | None = None) -> list[dict[str, Any]]:
        """Audit entries oldest first, optionally only those for ``order_id``."""
        with self._engine.connect() as conn:
            return audit.read_entries(conn, order_id)

    def audit_since(
        self,
        after: int = 0,
        *,
        limit: int | None = 200,
        events: Collection[str] | None = None,
        order_id: str | None = None,
    ) -> list[dict[str, Any]]:
        """Audit entries with ``seq`` above ``after``, oldest first, at most ``limit``
        (optionally only ``events`` and only for ``order_id``). For live feeds and polling."""
        with self._engine.connect() as conn:
            return audit.read_entries(conn, order_id, after=after, limit=limit, events=events)

    def audit_latest(
        self, event: str, *, before: int | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        """Return the newest entries for one event, optionally before an exclusive seq cursor."""
        with self._engine.connect() as conn:
            return audit.read_entries(
                conn, events=(event,), before=before, limit=limit, newest_first=True
            )

    def audit_count(self, event: str) -> int:
        """Count persisted entries for an event without loading their payloads."""
        with self._engine.connect() as conn:
            query = select(func.count()).select_from(audit_log).where(audit_log.c.event == event)
            return conn.execute(query).scalar_one()

    def audit_head(self) -> int:
        """The newest audit ``seq`` (0 for an empty log)."""
        with self._engine.connect() as conn:
            return int(conn.execute(select(func.max(audit_log.c.seq))).scalar() or 0)

    def verify_audit_chain(self) -> bool:
        """True if no audit entry was changed, inserted or removed (except at the very end)."""
        with self._engine.connect() as conn:
            return audit.verify_entries(audit.read_entries(conn))

    # Near-duplicate orders -------------------------------------------------------------------

    def record_fingerprint(self, customer_id: str, fingerprint: str, order_id: str) -> str | None:
        """Record that ``order_id`` has ``fingerprint``; return an earlier order of the same
        customer with a matching fingerprint inside the duplicate window, if any.

        Content fingerprints must be equal; image fingerprints match within
        ``max_image_distance`` bits. Recording the same entry twice is harmless.
        """
        now = self._now()
        earlier: str | None = None
        try:
            with self._engine.begin() as conn:
                earlier = self._earlier_match(conn, customer_id, fingerprint, order_id, now)
                already = conn.execute(
                    select(
                        exists().where(
                            fingerprints.c.customer_id == customer_id,
                            fingerprints.c.fingerprint == fingerprint,
                            fingerprints.c.order_id == order_id,
                        )
                    )
                ).scalar()
                if not already:
                    conn.execute(
                        insert(fingerprints).values(
                            customer_id=customer_id,
                            fingerprint=fingerprint,
                            order_id=order_id,
                            created_at=now,
                        )
                    )
        except IntegrityError:  # the same entry was recorded concurrently
            pass
        return earlier

    def _earlier_match(
        self, conn: Connection, customer_id: str, fingerprint: str, order_id: str, now: datetime
    ) -> str | None:
        rows = conn.execute(
            select(fingerprints.c.fingerprint, fingerprints.c.order_id)
            .where(
                fingerprints.c.customer_id == customer_id,
                fingerprints.c.order_id != order_id,
                fingerprints.c.created_at >= now - self._duplicate_window,
            )
            .order_by(fingerprints.c.created_at.desc(), fingerprints.c.id.desc())
        )
        for row in rows:
            if fingerprints_match(
                row.fingerprint, fingerprint, max_image_distance=self._max_image_distance
            ):
                return row.order_id
        return None


def _order_filters(
    query: Any,
    status: OrderStatus | None,
    customer_id: str | None,
    statuses: Collection[OrderStatus] | None,
) -> Any:
    if status is not None:
        query = query.where(orders.c.status == status.value)
    if statuses is not None:
        query = query.where(orders.c.status.in_(sorted(s.value for s in statuses)))
    if customer_id is not None:
        query = query.where(orders.c.customer_id == customer_id)
    return query


def _as_utc(moment: datetime) -> datetime:
    """``moment`` as an aware UTC datetime (naive values are taken to be UTC)."""
    return moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)


def _credit_payload(check: CreditCheck) -> dict[str, Any]:
    """The figures of an approval-time credit check, for its audit entry."""
    return {
        "reasons": check.reasons,
        "as_of": check.as_of,
        "order_value_paise": check.order_value_paise,
        "outstanding_before_paise": check.outstanding_paise,
        "outstanding_after_paise": check.exposure_paise,
        "credit_limit_paise": check.credit_limit_paise,
        "headroom_paise": check.credit_limit_paise - check.outstanding_paise,
        "overdue_paise": check.overdue_paise,
        "oldest_overdue_days": check.oldest_overdue_days,
        "overdue_grace_days": check.overdue_grace_days,
        "explanation": check.explanation,
    }
