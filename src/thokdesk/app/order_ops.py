"""Small pure helpers the pipeline uses on orders (no I/O, no model calls)."""

from __future__ import annotations

import secrets
from collections.abc import Iterable
from datetime import datetime

from thokdesk.domain.enums import (
    LineStatus,
    OrderAction,
    OrderStatus,
    PriceBasis,
    ReasonCode,
)
from thokdesk.domain.orders import Clarification, Decision, Order
from thokdesk.domain.pricing import Offer

# Letters only (no I/O/0/1 look-alikes, no digits) so an order id is never read as a quantity
# or an amount by the commitment checker.
_ID_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ"

_SHORT_LINES = frozenset({LineStatus.PART_FILLED, LineStatus.OUT_OF_STOCK})


def new_order_id() -> str:
    """A short random order id such as ``TD-KXQRPM``."""
    return "TD-" + "".join(secrets.choice(_ID_ALPHABET) for _ in range(6))


def dedupe[T](items: Iterable[T]) -> list[T]:
    """Remove repeats, keeping first-seen order."""
    return list(dict.fromkeys(items))


def bump_version(order: Order, now: datetime) -> Order:
    """A content change without a status change: new version, so older buttons become stale."""
    return order.model_copy(update={"version": order.version + 1, "updated_at": now})


def action_for(order: Order) -> OrderAction:
    """The decision action implied by a stored order's status and lines."""
    match order.status:
        case OrderStatus.HELD:
            return OrderAction.HOLD
        case OrderStatus.NEEDS_CLARIFICATION:
            return OrderAction.ASK
        case OrderStatus.REJECTED | OrderStatus.CANCELLED | OrderStatus.EXPIRED:
            return OrderAction.REJECT
    if any(line.status in _SHORT_LINES for line in order.lines):
        return OrderAction.PART_FILL
    return OrderAction.ACCEPT


def decision_from(
    order: Order,
    *,
    explanation: Iterable[str] = (),
    clarifications: Iterable[Clarification] = (),
) -> Decision:
    """Rebuild a Decision for a stored order, e.g. to render an owner card after a confirm tap."""
    return Decision(
        order=order,
        action=action_for(order),
        clarifications=list(clarifications),
        reason_codes=list(order.reason_codes),
        explanation=list(explanation),
    )


def apply_offer(order: Order, offer: Offer) -> Order | None:
    """Reprice the matching line at a verified offer's unit price.

    Returns ``None`` if no line matches the offer's SKU and unit at or above its minimum quantity.
    """
    lines = list(order.lines)
    for i, line in enumerate(lines):
        quote = line.quote
        if quote is None or quote.sku_id != offer.sku_id or quote.unit != offer.unit:
            continue
        if quote.qty < offer.min_qty:
            continue
        total = quote.qty * offer.unit_price_paise
        new_quote = quote.model_copy(
            update={
                "unit_price_paise": offer.unit_price_paise,
                "line_total_paise": total,
                "basis": PriceBasis.NEGOTIATED,
                "reason_codes": dedupe([*quote.reason_codes, ReasonCode.PRICE_ASK_ACCEPTED]),
                "next_slab": None,
            }
        )
        lines[i] = line.model_copy(update={"quote": new_quote})
        subtotal = order.subtotal_paise - quote.line_total_paise + total
        return order.model_copy(update={"lines": lines, "subtotal_paise": subtotal})
    return None


def offer_applied(order: Order, offer: Offer) -> bool:
    """True if a line is already priced at this offer."""
    return any(
        line.quote is not None
        and line.quote.basis is PriceBasis.NEGOTIATED
        and line.quote.sku_id == offer.sku_id
        and line.quote.unit_price_paise == offer.unit_price_paise
        for line in order.lines
    )
