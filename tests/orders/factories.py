"""Synthetic orders and a controllable clock for the orders tests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from thokdesk.domain import (
    InputKind,
    Language,
    LineStatus,
    Order,
    OrderLine,
    OrderLineDraft,
    OrderStatus,
    UnitKind,
)

T0 = datetime(2026, 12, 3, 9, 30, tzinfo=UTC)


@dataclass
class Clock:
    """A settable UTC clock for deterministic time windows."""

    now: datetime = T0

    def __call__(self) -> datetime:
        """The current fake time."""
        return self.now

    def advance(self, **delta: float) -> None:
        """Move the clock forward by ``timedelta(**delta)``."""
        self.now += timedelta(**delta)


def stock_line(
    line_no: int,
    sku_id: str,
    pieces: int,
    *,
    filled: int | None = None,
    status: LineStatus = LineStatus.OK,
) -> OrderLine:
    """A decided line asking for ``pieces`` of ``sku_id``."""
    return OrderLine(
        line_no=line_no,
        draft=OrderLineDraft(raw_text=f"{sku_id} {pieces}", product_text=sku_id),
        sku_id=sku_id,
        unit=UnitKind.PIECE,
        qty_in_unit=Decimal(pieces),
        qty_pieces=pieces,
        filled_pieces=filled,
        status=status,
    )


def make_order(
    order_id: str = "O-1",
    *lines: OrderLine,
    customer_id: str = "C001",
    status: OrderStatus = OrderStatus.RECEIVED,
    at: datetime = T0,
) -> Order:
    """An order with the given lines (none by default)."""
    return Order(
        order_id=order_id,
        customer_id=customer_id,
        input_kind=InputKind.TEXT,
        language=Language.HINGLISH,
        lines=list(lines),
        status=status,
        created_at=at,
        updated_at=at,
    )
