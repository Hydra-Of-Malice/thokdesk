"""Stock levels and per-order reservations.

``reserve`` never oversells, even with concurrent callers: each SKU is taken with a conditional
``UPDATE stock SET reserved = reserved + :qty WHERE sku_id = :sku AND on_hand - reserved >= :qty``.
If that matches no row, it reserves whatever is left with a second conditional update (after a
``SELECT ... FOR UPDATE`` on PostgreSQL; SQLite already holds its write lock at that point).
Reservations are recorded per (order, SKU), which makes ``reserve`` and ``release`` idempotent.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from sqlalchemy import Connection, case, delete, insert, select, update
from sqlalchemy.exc import IntegrityError

from thokdesk.domain import LineStatus, Order, StockLevel
from thokdesk.orders.tables import stock, stock_reservations

_RESERVABLE = frozenset({LineStatus.OK, LineStatus.PART_FILLED})
_MAX_ATTEMPTS = 5


def wanted_pieces(order: Order) -> dict[str, int]:
    """Pieces to reserve per SKU: ``filled_pieces`` (else ``qty_pieces``) of OK and part-filled
    lines, summed when a SKU appears on more than one line."""
    wanted: dict[str, int] = defaultdict(int)
    for line in order.lines:
        if line.status not in _RESERVABLE or line.sku_id is None:
            continue
        pieces = line.filled_pieces if line.filled_pieces is not None else line.qty_pieces
        if pieces:
            wanted[line.sku_id] += pieces
    return dict(wanted)


def reservations(conn: Connection, order_id: str) -> dict[str, int]:
    """What is currently reserved for ``order_id``, per SKU."""
    rows = conn.execute(
        select(stock_reservations.c.sku_id, stock_reservations.c.pieces).where(
            stock_reservations.c.order_id == order_id
        )
    )
    return {row.sku_id: row.pieces for row in rows}


def reserve(
    conn: Connection, order_id: str, wanted: dict[str, int], at: datetime
) -> dict[str, int]:
    """Reserve ``wanted`` pieces for ``order_id``; returns the pieces actually reserved per SKU.

    SKUs are locked in sorted order so concurrent orders cannot deadlock. A reservation row is
    written for every SKU, including those that got 0 pieces.
    """
    got: dict[str, int] = {}
    for sku_id in sorted(wanted):
        got[sku_id] = _reserve_sku(conn, sku_id, wanted[sku_id])
        conn.execute(
            insert(stock_reservations).values(
                order_id=order_id, sku_id=sku_id, pieces=got[sku_id], created_at=at
            )
        )
    return got


def _reserve_sku(conn: Connection, sku_id: str, pieces: int) -> int:
    if pieces <= 0:
        return 0
    if _take(conn, sku_id, pieces):
        return pieces
    for _ in range(_MAX_ATTEMPTS):
        row = conn.execute(
            select(stock.c.on_hand, stock.c.reserved)
            .where(stock.c.sku_id == sku_id)
            .with_for_update()
        ).first()
        left = 0 if row is None else row.on_hand - row.reserved
        if left <= 0:
            return 0
        take = min(left, pieces)
        if _take(conn, sku_id, take):
            return take
    return 0


def _take(conn: Connection, sku_id: str, pieces: int) -> bool:
    result = conn.execute(
        update(stock)
        .where(stock.c.sku_id == sku_id, stock.c.on_hand - stock.c.reserved >= pieces)
        .values(reserved=stock.c.reserved + pieces)
    )
    return result.rowcount == 1


def release(conn: Connection, order_id: str) -> None:
    """Give back everything reserved for ``order_id`` and forget the reservation."""
    for sku_id, pieces in sorted(reservations(conn, order_id).items()):
        if pieces <= 0:
            continue
        conn.execute(
            update(stock)
            .where(stock.c.sku_id == sku_id)
            .values(reserved=case((stock.c.reserved >= pieces, stock.c.reserved - pieces), else_=0))
        )
    conn.execute(delete(stock_reservations).where(stock_reservations.c.order_id == order_id))


def seed(conn: Connection, levels: list[StockLevel]) -> None:
    """Set absolute on-hand and reserved pieces for each SKU (insert or overwrite)."""
    for level in levels:
        values = {"on_hand": level.on_hand_pieces, "reserved": level.reserved_pieces}
        result = conn.execute(update(stock).where(stock.c.sku_id == level.sku_id).values(values))
        if result.rowcount == 0:
            conn.execute(insert(stock).values(sku_id=level.sku_id, **values))


def add_received(conn: Connection, received: dict[str, int]) -> None:
    """Increase on-hand pieces without disturbing reservations in the caller's transaction."""
    for sku_id, pieces in sorted(received.items()):
        increment = (
            update(stock).where(stock.c.sku_id == sku_id).values(on_hand=stock.c.on_hand + pieces)
        )
        if conn.execute(increment).rowcount:
            continue
        try:
            with conn.begin_nested():
                conn.execute(insert(stock).values(sku_id=sku_id, on_hand=pieces, reserved=0))
        except IntegrityError:  # another receipt created the stock row first
            conn.execute(increment)


def snapshot(conn: Connection) -> dict[str, StockLevel]:
    """Current stock per SKU."""
    rows = conn.execute(select(stock).order_by(stock.c.sku_id))
    return {
        row.sku_id: StockLevel(
            sku_id=row.sku_id, on_hand_pieces=row.on_hand, reserved_pieces=row.reserved
        )
        for row in rows
    }


class ReservationConflict(ValueError):
    """An order's reserved stock cannot fulfil the confirmed quantities."""


def consume(conn: Connection, order: Order) -> dict[str, int]:
    """Deduct this order's reserved pieces from on-hand stock and remove the reservation."""
    reserved = reservations(conn, order.order_id)
    if {sku: pieces for sku, pieces in reserved.items() if pieces} != wanted_pieces(order):
        raise ReservationConflict(f"stock reservation does not match order {order.order_id}")
    for sku_id, pieces in sorted(reserved.items()):
        if not pieces:
            continue
        result = conn.execute(
            update(stock)
            .where(stock.c.sku_id == sku_id, stock.c.on_hand >= pieces, stock.c.reserved >= pieces)
            .values(on_hand=stock.c.on_hand - pieces, reserved=stock.c.reserved - pieces)
        )
        if result.rowcount != 1:
            raise ReservationConflict(f"reserved stock is unavailable for {sku_id}")
    conn.execute(delete(stock_reservations).where(stock_reservations.c.order_id == order.order_id))
    return reserved
