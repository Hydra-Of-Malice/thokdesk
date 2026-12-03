"""Line quotes: reference price, MOQ rule, MRP cap and the next-slab upsell hint.

Priority for the unit price: a customer override valid today, then the best slab the quantity
reaches, then the list price. A line below the SKU's MOQ is sold at the list price.
"""

from __future__ import annotations

from datetime import date

from thokdesk.domain import (
    Customer,
    LineQuote,
    PriceBasis,
    QuantitySlab,
    ReasonCode,
    Sku,
    UnitKind,
)
from thokdesk.pricing.book import PriceBookIndex, unit_pieces
from thokdesk.pricing.errors import PricingError


def mrp_cap(sku: Sku, unit: UnitKind) -> int:
    """Legal ceiling for one ``unit``: MRP per piece x pieces in the unit (Legal Metrology)."""
    return sku.mrp_paise * unit_pieces(sku, unit)


def build_quote(
    book: PriceBookIndex,
    customer: Customer,
    sku_id: str,
    unit: UnitKind,
    qty: int,
    today: date,
) -> LineQuote:
    """Price ``qty`` x ``unit`` of ``sku_id`` for ``customer`` on business date ``today``.

    Raises ``PricingError`` for a non-positive quantity, an unknown SKU or price list, an
    uncountable unit, or a SKU missing from the customer's price list.
    """
    if qty <= 0:
        raise PricingError("quantity must be a positive integer")
    sku = book.sku(sku_id)
    qty_pieces = qty * unit_pieces(sku, unit)
    price_list = book.price_list(customer.price_list_id)
    list_price = book.list_price(price_list, sku, unit)
    slabs = book.slabs(price_list, sku, unit)

    override = None
    if book.below_moq(sku, qty_pieces):
        price, basis = list_price, PriceBasis.LIST_PRICE
        reasons = [ReasonCode.LIST_PRICE, ReasonCode.BELOW_MOQ_STANDARD_RATE]
    elif (override := book.override_price(customer.customer_id, sku, unit, today)) is not None:
        price, basis, reasons = override, PriceBasis.CUSTOMER_PRICE, [ReasonCode.CUSTOMER_PRICE]
    else:
        best_slab = min((p for _, need, p in slabs if need <= qty_pieces), default=list_price)
        if best_slab < list_price:
            price, basis, reasons = best_slab, PriceBasis.SLAB_PRICE, [ReasonCode.SLAB_PRICE]
        else:
            price, basis, reasons = list_price, PriceBasis.LIST_PRICE, [ReasonCode.LIST_PRICE]

    cap = mrp_cap(sku, unit)
    if price > cap:
        price = cap
        reasons.append(ReasonCode.PRICE_ABOVE_MRP)

    return LineQuote(
        sku_id=sku_id,
        unit=unit,
        qty=qty,
        unit_price_paise=price,
        line_total_paise=price * qty,
        basis=basis,
        reason_codes=reasons,
        next_slab=None if override is not None else _next_slab(slabs, qty_pieces, price),
    )


def _next_slab(
    slabs: list[tuple[QuantitySlab, int, int]], qty_pieces: int, price: int
) -> QuantitySlab | None:
    """The smallest not-yet-reached slab that would lower the unit price, if any."""
    for slab, need, slab_price in slabs:
        if need > qty_pieces and slab_price < price:
            return slab
    return None
