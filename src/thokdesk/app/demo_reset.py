"""Put the shared demo back to a known state: seed stock, and no order left half-way.

Public demo visitors share one database, so stock drains and orders pile up waiting. A reset:

1. closes every open order: those waiting for the shop or the owner expire (the store's own
   audited expiry, which releases their stock), and those on credit hold are cancelled;
2. restores every SKU's on-hand and reserved pieces to the seed values.

Booked orders, invoices, payments and the audit log are left exactly as they are, and no
message is sent to anyone. Called by ``POST /api/v1/demo/reset``, which exists only when
``DEMO_RESET_TOKEN`` is set.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from thokdesk.app.runtime import Runtime
from thokdesk.domain.enums import OrderStatus, ReasonCode

EXPIRING = (
    OrderStatus.NEEDS_CLARIFICATION,
    OrderStatus.AWAITING_CUSTOMER_CONFIRMATION,
    OrderStatus.AWAITING_OWNER_APPROVAL,
)
_ANY_AGE = timedelta(microseconds=1)


def reset_demo(runtime: Runtime, *, actor: str = "demo-reset") -> dict[str, Any]:
    """Close open orders and restore seed stock. Returns what changed (also audited)."""
    pipeline = runtime.pipeline
    expired = runtime.store.expire_stale(
        now=pipeline.now() + _ANY_AGE, older_than=_ANY_AGE, statuses=EXPIRING
    )
    cancelled: list[str] = []
    for order in runtime.store.list_orders(OrderStatus.HELD, limit=None):
        with pipeline.order_lock(order.order_id):
            current = runtime.store.get_order(order.order_id)
            if current is None or current.status is not OrderStatus.HELD:
                continue
            closed = pipeline.move(current, OrderStatus.CANCELLED, ReasonCode.OWNER_REJECTED)
            pipeline.release_stock(closed)
            pipeline.save(closed, "demo_reset_cancelled", {"actor": actor})
            cancelled.append(order.order_id)
    with pipeline._stock_lock:
        runtime.store.seed_stock(runtime.world.stock)
    result = {
        "expired": expired,
        "cancelled": cancelled,
        "stock_restored": len(runtime.world.stock),
    }
    pipeline.audit(
        "demo_reset",
        {
            "actor": actor,
            "expired": len(expired),
            "cancelled": len(cancelled),
            "stock_restored": result["stock_restored"],
        },
    )
    return result


__all__ = ["EXPIRING", "reset_demo"]
