"""View models for the owner dashboard (plain dicts the Jinja templates render)."""

from __future__ import annotations

from typing import Any

from thokdesk.channels.buttons import sign_button
from thokdesk.domain.enums import OrderStatus
from thokdesk.domain.orders import Order
from thokdesk.domain.world import World
from thokdesk.pricing import format_inr


def inr(paise: int | None) -> str:
    """Rupees for display via ``pricing.format_inr``; ``-`` when there is no amount."""
    return "-" if paise is None else format_inr(paise)


def pending_negotiation(order: Order) -> int | None:
    """Index of the latest price request waiting for the owner, if any."""
    for i in range(len(order.negotiations) - 1, -1, -1):
        if order.negotiations[i].needs_owner:
            return i
    return None


def order_actions(order: Order, secret: bytes) -> list[dict[str, str]]:
    """Approve/Reject buttons for the dashboard, each with a signed token for this version."""

    def action(label: str, route: str, name: str, style: str) -> dict[str, str]:
        token = sign_button(order.order_id, order.version, name, secret)
        target = "price" if name.startswith("offer_") else "order"
        return {"label": label, "route": route, "token": token, "style": style, "target": target}

    actions: list[dict[str, str]] = []
    index = pending_negotiation(order)
    if index is not None:
        actions += [
            action("Approve price", "approve", f"offer_ok.{index}", "ok"),
            action("Decline price", "reject", f"offer_no.{index}", "no"),
        ]
    if order.status is OrderStatus.AWAITING_OWNER_APPROVAL:
        actions += [
            action("Approve order", "approve", "approve", "ok"),
            action("Reject", "reject", "reject", "no"),
        ]
    elif order.status is OrderStatus.HELD:
        actions += [
            action("Override hold", "approve", "approve", "warn"),
            action("Reject", "reject", "reject", "no"),
        ]
    return actions


def order_card(order: Order, world: World, secret: bytes) -> dict[str, Any]:
    """Everything the dashboard shows about one order."""
    skus = world.catalogue.by_id()
    shop = next((c for c in world.customers if c.customer_id == order.customer_id), None)
    lines = []
    for line in order.lines:
        sku = skus.get(line.sku_id or "")
        quote = line.quote
        lines.append(
            {
                "no": line.line_no,
                "heard": line.draft.raw_text,
                "product": f"{sku.name} ({sku.pack_size})" if sku else "-",
                "qty": f"{line.qty_in_unit.normalize():f}" if line.qty_in_unit is not None else "?",
                "unit": line.unit.value if line.unit else "?",
                "pieces": line.qty_pieces,
                "filled": line.filled_pieces,
                "unit_price": inr(quote.unit_price_paise) if quote else "-",
                "unit_price_per": quote.unit.value if quote else "",
                "total": inr(quote.line_total_paise) if quote else "-",
                "basis": quote.basis.value if quote else "",
                "status": line.status.value,
                "confidence": round(line.match.confidence * 100) if line.match else None,
                "match": line.match.status.value if line.match else "-",
                "reasons": [r.value for r in line.reason_codes],
            }
        )
    negotiation = None
    if order.negotiations:
        latest = order.negotiations[-1]
        negotiation = {
            "band": latest.band.value,
            "round": latest.ask.round,
            "asked": inr(latest.ask.asked_unit_price_paise),
            "reference": inr(latest.reference_price_paise),
            "recommendation": inr(latest.owner_recommendation_paise),
            "counter": inr(latest.counter_offer.unit_price_paise) if latest.counter_offer else "-",
            "needs_owner": latest.needs_owner,
            "qty": f"{latest.ask.qty} {latest.ask.unit.value}",
            "reasons": [r.value for r in latest.reason_codes],
        }
    return {
        "order_id": order.order_id,
        "version": order.version,
        "status": order.status.value,
        "shop": shop.shop_name if shop else order.customer_id,
        "area": shop.area if shop else "",
        "channel": order.channel,
        "input_kind": order.input_kind.value,
        "language": order.language.value,
        "created": order.created_at.strftime("%d %b %H:%M"),
        "subtotal": inr(order.subtotal_paise),
        "reasons": [r.value for r in order.reason_codes],
        "lines": lines,
        "negotiation": negotiation,
        "actions": order_actions(order, secret),
    }
