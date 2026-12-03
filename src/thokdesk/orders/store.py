"""Persistence for orders, stock, idempotency keys, fingerprints and the audit log.

SQLAlchemy 2.x Core with portable SQL: the same code runs on SQLite (default, and in-memory for
tests) and PostgreSQL (``DATABASE_URL=postgresql+psycopg://...``, optional ``postgres`` extra).
Every public method runs in its own transaction.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import Connection, exists, insert, select, update
from sqlalchemy.exc import IntegrityError

from thokdesk.domain import Order, OrderStatus, StockLevel
from thokdesk.orders import audit
from thokdesk.orders import stock as stock_ops
from thokdesk.orders.db import make_engine, utc_now
from thokdesk.orders.fingerprints import fingerprints_match
from thokdesk.orders.state_machine import TERMINAL_STATUSES
from thokdesk.orders.tables import (
    fingerprints,
    metadata,
    order_versions,
    orders,
    processed_messages,
)

logger = logging.getLogger(__name__)

_AUDIT_ATTEMPTS = 20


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

    # Orders ----------------------------------------------------------------------------------

    def save_order(self, order: Order) -> None:
        """Insert or update ``order`` and append its version to ``order_versions``.

        A newer version replaces the stored one; the identical version is a no-op; anything else
        raises :class:`StaleOrderVersion` (optimistic concurrency: bump the version through
        ``orders.transition`` before saving a change).
        """
        for attempt in range(2):
            try:
                with self._engine.begin() as conn:
                    self._save_order(conn, order)
                return
            except IntegrityError as err:  # a concurrent writer saved the same order first
                if attempt:
                    raise StaleOrderVersion(order.order_id, order.version, None) from err

    def _save_order(self, conn: Connection, order: Order) -> None:
        data = order.model_dump_json()
        current = conn.execute(
            select(orders.c.version, orders.c.data)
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
        elif order.version == current.version and data == current.data:
            return
        else:
            raise StaleOrderVersion(order.order_id, order.version, current.version)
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

    def list_orders(self, status: OrderStatus | None = None, limit: int = 100) -> list[Order]:
        """Orders, most recently updated first, optionally only those in ``status``."""
        query = select(orders.c.data).order_by(orders.c.updated_at.desc(), orders.c.order_id)
        if status is not None:
            query = query.where(orders.c.status == status.value)
        return self._load_orders(query.limit(limit))

    def _load_orders(self, query: Any) -> list[Order]:
        with self._engine.connect() as conn:
            return [Order.model_validate_json(data) for data in conn.execute(query).scalars()]

    # Stock -----------------------------------------------------------------------------------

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
