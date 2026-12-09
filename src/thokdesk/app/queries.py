"""Read models shared by the HTML dashboard and the JSON API: the approval queue, blocked
replies and the business stats."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from thokdesk.app.metering import EVENT as MODEL_CALLS_EVENT
from thokdesk.app.metering import model_stats
from thokdesk.app.pipeline import entry_event, entry_payload
from thokdesk.app.runtime import Runtime
from thokdesk.app.storefronts import (
    filter_orders_by_storefront,
    order_value_in,
    sku_in_storefront,
    storefront_by_key,
)
from thokdesk.app.views import pending_negotiation
from thokdesk.domain.enums import LineStatus, OrderStatus
from thokdesk.domain.orders import Order
from thokdesk.pricing import format_inr

OPEN_STATUSES = frozenset(
    {
        OrderStatus.RECEIVED,
        OrderStatus.NEEDS_CLARIFICATION,
        OrderStatus.AWAITING_CUSTOMER_CONFIRMATION,
        OrderStatus.AWAITING_OWNER_APPROVAL,
        OrderStatus.HELD,
    }
)
BOOKED_STATUSES = frozenset({OrderStatus.APPROVED, OrderStatus.DISPATCHED, OrderStatus.DELIVERED})
"""Owner-approved orders, whatever happened to them since."""
STATS_SCAN_LIMIT = 5000


def approval_queue(runtime: Runtime) -> list[Order]:
    """Orders that wait for the owner: approval, credit holds and price requests; newest first."""
    store = runtime.store
    waiting = store.list_orders(OrderStatus.AWAITING_OWNER_APPROVAL)
    held = store.list_orders(OrderStatus.HELD)
    pricing = [
        o
        for o in store.list_orders(OrderStatus.AWAITING_CUSTOMER_CONFIRMATION)
        if pending_negotiation(o) is not None
    ]
    return sorted([*waiting, *held, *pricing], key=lambda o: o.updated_at, reverse=True)


def blocked_outbound(runtime: Runtime, limit: int = 8) -> list[dict[str, Any]]:
    """The newest outgoing messages the gate stopped, with the reasons."""
    blocked = []
    for entry in reversed(runtime.store.audit_log(None)):
        payload = entry_payload(entry)
        if entry_event(entry) == "outbound" and payload.get("released") is False:
            blocked.append(
                {
                    "seq": entry.get("seq"),
                    "at": entry.get("created_at"),
                    "order_id": entry.get("order_id"),
                    "text": payload.get("text"),
                    "reasons": payload.get("reason_codes", []),
                    "violations": payload.get("violations", []),
                }
            )
            if len(blocked) >= limit:
                break
    return blocked


def _money(paise: int) -> dict[str, Any]:
    return {"paise": paise, "display": format_inr(paise)}


def business_stats(
    runtime: Runtime,
    *,
    days: int = 7,
    now: datetime | None = None,
    storefront: str | None = None,
) -> dict[str, Any]:
    """Owner KPIs over the last ``days`` days (by order creation time, UTC calendar days).

    With ``storefront`` (a key), every order count, mix, line figure and negotiation count covers
    only the orders that belong to that storefront, and every value (approved, awaiting, average,
    per-day, per-shop) is the sum of that order's lines in the storefront's categories. Top SKUs
    list the storefront's SKUs only. ``models`` (SIE and Sarvam calls), ``blocked_replies`` and
    ``last_order_at`` stay desk-wide, because they are not recorded per storefront.
    """
    front = storefront_by_key(storefront)
    now = (now or datetime.now(UTC)).astimezone(UTC)
    start_day = (now - timedelta(days=days - 1)).date()
    scanned = runtime.store.list_orders(None, STATS_SCAN_LIMIT)
    newest = max((o.created_at for o in scanned), default=None)
    orders = [o for o in scanned if o.created_at.astimezone(UTC).date() >= start_day]
    if front is not None:
        orders = filter_orders_by_storefront(orders, front.key, runtime.world, runtime.store)

    def value(order: Order) -> int:
        return order_value_in(order, runtime.world, front) if front else order.subtotal_paise

    skus = runtime.world.catalogue.by_id()
    shops = {c.customer_id: c for c in runtime.world.customers}

    by_status = Counter(o.status.value for o in orders)
    approved = [o for o in orders if o.status in BOOKED_STATUSES]
    per_day: dict[str, dict[str, int]] = {
        (start_day + timedelta(days=i)).isoformat(): {"orders": 0, "approved": 0, "value_paise": 0}
        for i in range(days)
    }
    sku_pieces: Counter[str] = Counter()
    shop_value: Counter[str] = Counter()
    lines_total = lines_auto = 0
    confidences: list[float] = []
    for order in orders:
        day = per_day.get(order.created_at.astimezone(UTC).date().isoformat())
        if day is not None:
            day["orders"] += 1
        for line in order.lines:
            lines_total += 1
            if line.status in (LineStatus.OK, LineStatus.PART_FILLED):
                lines_auto += 1
            if line.match is not None and line.match.sku_id:
                confidences.append(line.match.confidence)
        if order.status in BOOKED_STATUSES:
            if day is not None:
                day["approved"] += 1
                day["value_paise"] += value(order)
            shop_value[order.customer_id] += value(order)
            for line in order.lines:
                sku = skus.get(line.sku_id) if line.sku_id else None
                if front is not None and (sku is None or not sku_in_storefront(sku, front)):
                    continue
                if line.sku_id and line.filled_pieces:
                    sku_pieces[line.sku_id] += line.filled_pieces

    negotiations = [n for o in orders for n in o.negotiations]
    booked = sum(1 for o in orders if o.status in BOOKED_STATUSES)
    decided = booked + by_status.get("rejected", 0)
    return {
        "window": {"days": days, "from": start_day.isoformat(), "to": now.date().isoformat()},
        "last_order_at": newest.astimezone(UTC).isoformat() if newest else None,
        "orders": {
            "total": len(orders),
            "by_status": dict(by_status),
            "open": sum(1 for o in orders if o.status in OPEN_STATUSES),
            "booked": booked,
            "approval_rate": round(booked / decided, 4) if decided else None,
        },
        "value": {
            "approved": _money(sum(value(o) for o in approved)),
            "awaiting_approval": _money(
                sum(value(o) for o in orders if o.status is OrderStatus.AWAITING_OWNER_APPROVAL)
            ),
            "average_approved_order": _money(
                sum(value(o) for o in approved) // len(approved) if approved else 0
            ),
        },
        "lines": {
            "total": lines_total,
            "auto_accepted": lines_auto,
            "coverage": round(lines_auto / lines_total, 4) if lines_total else None,
            "mean_match_confidence": (
                round(sum(confidences) / len(confidences), 4) if confidences else None
            ),
        },
        "models": model_stats(
            runtime.store.audit_latest(MODEL_CALLS_EVENT, limit=STATS_SCAN_LIMIT),
            since=datetime.combine(start_day, datetime.min.time(), tzinfo=UTC),
            prices=runtime.settings.model_prices or None,
        ),
        "negotiation": {
            "asks": len(negotiations),
            "by_band": dict(Counter(n.band.value for n in negotiations)),
            "waiting_for_owner": sum(1 for o in orders if pending_negotiation(o) is not None),
        },
        "mix": {
            "input_kind": dict(Counter(o.input_kind.value for o in orders)),
            "language": dict(Counter(o.language.value for o in orders)),
            "channel": dict(Counter(o.channel for o in orders)),
        },
        "top_skus": [
            {
                "sku_id": sku_id,
                "name": skus[sku_id].name if sku_id in skus else None,
                "pieces": pieces,
            }
            for sku_id, pieces in sku_pieces.most_common(10)
        ],
        "top_shops": [
            {
                "customer_id": cid,
                "shop_name": shops[cid].shop_name if cid in shops else None,
                **_money(value),
            }
            for cid, value in shop_value.most_common(10)
        ],
        "per_day": [{"date": d, **v} for d, v in per_day.items()],
        "blocked_replies": len(blocked_outbound(runtime, limit=1000)),
    }


def group_by_customer(orders: list[Order]) -> dict[str, list[Order]]:
    """Orders keyed by customer id, preserving order."""
    grouped: dict[str, list[Order]] = defaultdict(list)
    for order in orders:
        grouped[order.customer_id].append(order)
    return dict(grouped)
