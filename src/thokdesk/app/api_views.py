"""JSON shapes for the ``/api/v1`` endpoints.

Money is returned twice: as integer paise (``*_paise``) for arithmetic and as a display string
(``*_display``) from ``pricing.format_inr``, so a frontend never formats rupees itself. Secret
pricing data (landed cost, the price floor) is never part of any shape here.
"""

from __future__ import annotations

from typing import Any

from thokdesk.app.guests import GUEST_AREA
from thokdesk.app.storefronts import storefront_names, storefronts_of
from thokdesk.app.views import order_card, pending_negotiation
from thokdesk.domain.catalogue import Sku, StockLevel
from thokdesk.domain.customers import Customer, CustomerHistory, LedgerSummary
from thokdesk.domain.orders import Order
from thokdesk.domain.world import World
from thokdesk.pricing import format_inr


def money(paise: int | None) -> dict[str, Any]:
    """``{"paise": n, "display": "₹..."}``, or nulls when there is no amount."""
    if paise is None:
        return {"paise": None, "display": None}
    return {"paise": paise, "display": format_inr(paise)}


def shop_of(world: World, customer_id: str) -> Customer | None:
    """The customer record for ``customer_id``, if it exists."""
    return next((c for c in world.customers if c.customer_id == customer_id), None)


def order_summary(order: Order, world: World, recorded: str | None = None) -> dict[str, Any]:
    """One row of an order list. ``recorded`` is the storefront stored for the order, if any;
    ``storefronts`` lists the names of the storefronts the order belongs to."""
    shop = shop_of(world, order.customer_id)
    return {
        "order_id": order.order_id,
        "version": order.version,
        "status": order.status.value,
        "customer_id": order.customer_id,
        "shop_name": shop.shop_name if shop else None,
        "area": shop.area if shop else None,
        "guest": bool(shop and shop.area == GUEST_AREA),
        "channel": order.channel,
        "input_kind": order.input_kind.value,
        "language": order.language.value,
        "line_count": len(order.lines),
        "storefronts": storefront_names(storefronts_of(order, world, recorded)),
        "subtotal": money(order.subtotal_paise),
        "reason_codes": [r.value for r in order.reason_codes],
        "price_request_pending": pending_negotiation(order) is not None,
        "created_at": order.created_at.isoformat(),
        "updated_at": order.updated_at.isoformat(),
    }


def order_detail(
    order: Order, world: World, secret: bytes, audit: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """The full order: stored JSON, the dashboard view (with signed action tokens) and audit."""
    body: dict[str, Any] = {
        "summary": order_summary(order, world),
        "order": order.model_dump(mode="json"),
        "view": order_card(order, world, secret),
    }
    if audit is not None:
        body["audit"] = audit
    return body


def ledger_view(ledger: LedgerSummary, customer: Customer) -> dict[str, Any]:
    """A shop's credit position with headroom against its limit."""
    return {
        "as_of": ledger.as_of.isoformat(),
        "credit_limit": money(customer.credit_limit_paise),
        "credit_days": customer.credit_days,
        "outstanding": money(ledger.outstanding_paise),
        "overdue": money(ledger.overdue_paise),
        "headroom": money(max(0, customer.credit_limit_paise - ledger.outstanding_paise)),
        "oldest_overdue_days": ledger.oldest_overdue_days,
        "open_invoices": [
            {
                "invoice_id": inv.invoice_id,
                "issued_on": inv.issued_on.isoformat(),
                "due_on": inv.due_on.isoformat(),
                "amount": money(inv.amount_paise),
                "paid": money(inv.paid_paise),
                "outstanding": money(inv.outstanding_paise),
                "days_overdue": inv.days_overdue(ledger.as_of),
            }
            for inv in ledger.open_invoices
        ],
    }


def customer_summary(customer: Customer, ledger: LedgerSummary | None = None) -> dict[str, Any]:
    """One row of the customer list. A guest demo shop's number is never shown (``wa_id`` is
    empty and ``guest`` is true): it is a visitor's real phone number."""
    guest = customer.area == GUEST_AREA
    row: dict[str, Any] = {
        "customer_id": customer.customer_id,
        "shop_name": customer.shop_name,
        "contact_name": customer.contact_name,
        "wa_id": "" if guest else customer.wa_id,
        "guest": guest,
        "area": customer.area,
        "tier": customer.tier.value,
        "preferred_language": customer.preferred_language.value,
        "sender_tier": customer.sender_tier.value,
        "price_list_id": customer.price_list_id,
        "gst_state_code": customer.gst_state_code,
        "gstin": customer.gstin,
    }
    if ledger is not None:
        row["outstanding"] = money(ledger.outstanding_paise)
        row["overdue"] = money(ledger.overdue_paise)
        row["oldest_overdue_days"] = ledger.oldest_overdue_days
        row["credit_limit"] = money(customer.credit_limit_paise)
    return row


def history_view(history: CustomerHistory, skus: dict[str, Sku]) -> list[dict[str, Any]]:
    """What a shop usually buys, most ordered first."""
    items = sorted(history.items.values(), key=lambda i: (-i.times_ordered, i.sku_id))
    return [
        {
            "sku_id": item.sku_id,
            "name": skus[item.sku_id].name if item.sku_id in skus else None,
            "times_ordered": item.times_ordered,
            "median_qty_pieces": item.median_qty_pieces,
            "max_qty_pieces": item.max_qty_pieces,
            "last_ordered_on": item.last_ordered_on.isoformat(),
        }
        for item in items
    ]


def stock_view(level: StockLevel | None) -> dict[str, int]:
    """On-hand, reserved and available pieces (zeros when the SKU has no stock row)."""
    if level is None:
        return {"on_hand_pieces": 0, "reserved_pieces": 0, "available_pieces": 0}
    return {
        "on_hand_pieces": level.on_hand_pieces,
        "reserved_pieces": level.reserved_pieces,
        "available_pieces": level.available_pieces,
    }


def sku_view(
    sku: Sku, level: StockLevel | None, world: World, *, with_prices: bool = False
) -> dict[str, Any]:
    """One catalogue item with its stock and, optionally, its list prices and slabs."""
    row: dict[str, Any] = {
        "sku_id": sku.sku_id,
        "name": sku.name,
        "brand": sku.brand,
        "category": sku.category,
        "variant": sku.variant,
        "pack_size": sku.pack_size,
        "mrp": money(sku.mrp_paise),
        "price_point": money(sku.price_point_paise),
        "pieces_per_case": sku.pieces_per_case,
        "pieces_per_inner": sku.pieces_per_inner,
        "pieces_per_strip": sku.pieces_per_strip,
        "hsn": sku.hsn,
        "gst_percent": sku.gst_bp / 100,
        "active": sku.active,
        "stock": stock_view(level),
    }
    if with_prices:
        row["aliases"] = list(sku.aliases)
        row["prices"] = [
            {
                "price_list_id": pl.price_list_id,
                "price_list": pl.name,
                "list": [
                    {"unit": e.unit.value, **money(e.price_paise)}
                    for e in pl.entries
                    if e.sku_id == sku.sku_id
                ],
                "slabs": [
                    {"unit": s.unit.value, "min_qty": s.min_qty, **money(s.price_paise)}
                    for s in pl.slabs
                    if s.sku_id == sku.sku_id
                ],
            }
            for pl in world.price_book.price_lists
        ]
        row["moq"] = [
            {"unit": m.unit.value, "min_qty": m.min_qty}
            for m in world.price_book.moqs
            if m.sku_id == sku.sku_id
        ]
    return row


def sku_matches(sku: Sku, query: str) -> bool:
    """Case-insensitive search over id, name, brand, category, variant and aliases."""
    needle = query.casefold().strip()
    if not needle:
        return True
    haystack = [sku.sku_id, sku.name, sku.brand, sku.category, sku.variant or "", *sku.aliases]
    return any(needle in field.casefold() for field in haystack)
