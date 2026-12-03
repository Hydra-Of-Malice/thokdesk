"""Applying a committed offer to an order: the only way a negotiated price reaches an order line.

Both functions are pure. They do not verify signatures or expiry: call
``PriceEngine.verify_offer`` first, because only a verified offer may change a price.
"""

from __future__ import annotations

from thokdesk.domain import Offer, Order, OrderLine, PriceBasis, ReasonCode


def apply_offer(order: Order, offer: Offer) -> Order | None:
    """Reprice the first line the offer covers at the offer's unit price.

    A line is covered when it belongs to the offer's customer and its quote has the offer's SKU
    and unit, a quantity of at least ``offer.min_qty``, and a unit price at or above the offer's
    (an offer never raises a price). The line's quote becomes ``NEGOTIATED`` with
    ``PRICE_ASK_ACCEPTED``, its ``next_slab`` hint is dropped, and the order subtotal moves by
    the line's difference. Returns ``None`` if no line is covered.
    """
    if offer.customer_id != order.customer_id:
        return None
    lines = list(order.lines)
    for i, line in enumerate(lines):
        if not _covers(offer, line):
            continue
        quote = line.quote
        assert quote is not None  # _covers checked it
        total = quote.qty * offer.unit_price_paise
        codes = list(dict.fromkeys([*quote.reason_codes, ReasonCode.PRICE_ASK_ACCEPTED]))
        new_quote = quote.model_copy(
            update={
                "unit_price_paise": offer.unit_price_paise,
                "line_total_paise": total,
                "basis": PriceBasis.NEGOTIATED,
                "reason_codes": codes,
                "next_slab": None,
            }
        )
        lines[i] = line.model_copy(update={"quote": new_quote})
        subtotal = order.subtotal_paise - quote.line_total_paise + total
        return order.model_copy(update={"lines": lines, "subtotal_paise": subtotal})
    return None


def offer_applied(order: Order, offer: Offer) -> bool:
    """True if a line is already priced at this offer (same SKU, unit and negotiated price)."""
    return any(
        line.quote is not None
        and line.quote.basis is PriceBasis.NEGOTIATED
        and line.quote.sku_id == offer.sku_id
        and line.quote.unit == offer.unit
        and line.quote.unit_price_paise == offer.unit_price_paise
        for line in order.lines
    )


def _covers(offer: Offer, line: OrderLine) -> bool:
    quote = line.quote
    return (
        quote is not None
        and quote.sku_id == offer.sku_id
        and quote.unit == offer.unit
        and quote.qty >= offer.min_qty
        and offer.unit_price_paise <= quote.unit_price_paise
    )
