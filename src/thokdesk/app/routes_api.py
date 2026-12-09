"""JSON API for a separate frontend: orders, customers, catalogue and stock (read side).

Every route needs the owner token, as ``Authorization: Bearer <OWNER_DASHBOARD_TOKEN>`` (or the
dashboard's HTTP Basic login). Browser origins allowed to call it are set with
``CORS_ALLOW_ORIGINS``. The OpenAPI schema is at ``/api/openapi.json`` and the interactive docs
at ``/api/docs``.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from thokdesk import __version__
from thokdesk.app.api_views import (
    customer_summary,
    history_view,
    ledger_view,
    order_detail,
    order_summary,
    sku_matches,
    sku_view,
    stock_view,
)
from thokdesk.app.guests import GUEST_AREA
from thokdesk.app.pipeline import entry_event, entry_payload
from thokdesk.app.runtime import Runtime
from thokdesk.app.security import require_owner
from thokdesk.app.storefronts import (
    STOREFRONTS,
    filter_orders_by_storefront,
    sku_in_storefront,
    storefront_param,
)
from thokdesk.app.web import get_runtime
from thokdesk.domain.enums import OrderStatus

router = APIRouter(prefix="/api/v1", tags=["api"], dependencies=[Depends(require_owner)])
RuntimeDep = Annotated[Runtime, Depends(get_runtime)]
MAX_PAGE = 200


def audit_view(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Audit entries as ``{seq, event, at, order_id, payload}``."""
    return [
        {
            "seq": e.get("seq"),
            "event": entry_event(e),
            "at": e.get("created_at"),
            "order_id": e.get("order_id"),
            "payload": entry_payload(e),
        }
        for e in entries
    ]


def _statuses(raw: str | None) -> list[OrderStatus] | None:
    if not raw:
        return None
    try:
        return [OrderStatus(part.strip()) for part in raw.split(",") if part.strip()]
    except ValueError as err:
        valid = ", ".join(s.value for s in OrderStatus)
        raise HTTPException(status_code=422, detail=f"Unknown status. Use: {valid}") from err


@router.get("/meta")
async def meta(runtime: RuntimeDep) -> dict[str, Any]:
    """Who this desk is and how it runs: distributor, business date, mode, enums."""
    return {
        "distributor": runtime.world.distributor_name,
        "business_date": runtime.world.today.isoformat(),
        "version": __version__,
        "mode": runtime.settings.thokdesk_provider_mode,
        "whatsapp": runtime.whatsapp is not None,
        "kill_switch": runtime.pipeline.kill_switch,
        "ready": runtime.ready,
        "order_statuses": [s.value for s in OrderStatus],
        "categories": sorted({s.category for s in runtime.world.catalogue.skus}),
        "areas": sorted({c.area for c in runtime.world.customers}),
        "guest_demo": guest_demo_meta(runtime),
        "storefronts": [{"key": f.key, "name": f.name, "blurb": f.blurb} for f in STOREFRONTS],
    }


def guest_demo_meta(runtime: Runtime) -> dict[str, Any]:
    """Whether the website may offer the WhatsApp guest demo, and with which number. Enabled
    only when ``GUEST_DEMO`` is on, a WhatsApp client is configured and a display number set."""
    settings = runtime.settings
    number = "".join(ch for ch in settings.whatsapp_display_number if ch.isdigit())
    enabled = bool(settings.guest_demo and runtime.whatsapp is not None and number)
    greetings = [g.strip() for g in settings.guest_greetings.split(",") if g.strip()]
    join_text = greetings[0] if greetings else f"{settings.guest_join_word.strip().upper()} demo"
    return {
        "enabled": enabled,
        "number": number if enabled else None,
        "join_text": join_text,
        "seller_code": settings.demo_seller_code if enabled else None,
        "ttl_hours": settings.guest_ttl_hours,
        "credit_limit_paise": settings.guest_credit_limit_paise,
    }


@router.get("/orders")
async def list_orders(
    runtime: RuntimeDep,
    status: Annotated[str | None, Query(description="One status or a comma list")] = None,
    customer_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    storefront: Annotated[str | None, Query(description="A storefront key")] = None,
) -> dict[str, Any]:
    """Orders, most recently updated first, filtered and paged. With ``storefront``, only the
    orders that belong to it; ``total`` is then the filtered count."""
    statuses = _statuses(status)
    front = storefront_param(storefront)

    def build() -> dict[str, Any]:
        store = runtime.store
        if front is None:
            rows = store.list_orders(
                None, limit, offset=offset, customer_id=customer_id, statuses=statuses
            )
            total = store.count_orders(customer_id=customer_id, statuses=statuses)
        else:
            matches = filter_orders_by_storefront(
                store.list_orders(None, None, customer_id=customer_id, statuses=statuses),
                front.key,
                runtime.world,
                store,
            )
            total = len(matches)
            rows = matches[offset : offset + limit]
        recorded = store.order_storefronts([o.order_id for o in rows])
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "items": [order_summary(o, runtime.world, recorded.get(o.order_id)) for o in rows],
        }

    return await run_in_threadpool(build)


@router.get("/orders/{order_id}")
async def get_order(order_id: str, runtime: RuntimeDep) -> dict[str, Any]:
    """One order: stored JSON, display view with signed action tokens, and its audit trail."""

    def build() -> dict[str, Any] | None:
        order = runtime.store.get_order(order_id)
        if order is None:
            return None
        audit = audit_view(runtime.store.audit_log(order_id))
        return order_detail(order, runtime.world, runtime.pipeline.secret, audit)

    body = await run_in_threadpool(build)
    if body is None:
        raise HTTPException(status_code=404, detail="No such order")
    return body


@router.get("/orders/{order_id}/versions")
async def order_versions(order_id: str, runtime: RuntimeDep) -> dict[str, Any]:
    """Every saved version of one order, oldest first (how it changed)."""
    versions = await run_in_threadpool(runtime.store.order_history, order_id)
    if not versions:
        raise HTTPException(status_code=404, detail="No such order")
    return {"order_id": order_id, "versions": [v.model_dump(mode="json") for v in versions]}


@router.get("/customers")
async def list_customers(
    runtime: RuntimeDep,
    q: str = "",
    area: str | None = None,
    overdue_only: bool = False,
) -> dict[str, Any]:
    """Shops with their credit position; ``q`` searches name, contact, id and phone."""
    needle = q.casefold().strip()

    def build() -> dict[str, Any]:
        rows = []
        for customer in runtime.world.customers:
            fields = [
                customer.customer_id,
                customer.shop_name,
                customer.contact_name or "",
                "" if customer.area == GUEST_AREA else customer.wa_id,
            ]
            if needle and not any(needle in f.casefold() for f in fields):
                continue
            if area and customer.area != area:
                continue
            ledger = runtime.pipeline.ledger(customer)
            if overdue_only and ledger.overdue_paise == 0:
                continue
            rows.append(customer_summary(customer, ledger))
        return {"total": len(rows), "items": rows}

    return await run_in_threadpool(build)


@router.get("/customers/{customer_id}")
async def get_customer(customer_id: str, runtime: RuntimeDep) -> dict[str, Any]:
    """One shop: profile, credit ledger, usual items and recent orders."""
    customer = next((c for c in runtime.world.customers if c.customer_id == customer_id), None)
    if customer is None:
        raise HTTPException(status_code=404, detail="No such customer")

    def build() -> dict[str, Any]:
        ledger = runtime.pipeline.ledger(customer)
        skus = runtime.world.catalogue.by_id()
        recent = runtime.store.list_orders(None, 20, customer_id=customer_id)
        return {
            "customer": customer_summary(customer),
            "buyer_item_codes": customer.buyer_item_codes,
            "ledger": ledger_view(ledger, customer),
            "usual_items": history_view(runtime.world.history(customer_id), skus),
            "recent_orders": [order_summary(o, runtime.world) for o in recent],
            "order_count": runtime.store.count_orders(customer_id=customer_id),
        }

    return await run_in_threadpool(build)


@router.get("/catalogue")
async def list_catalogue(
    runtime: RuntimeDep,
    q: str = "",
    category: str | None = None,
    brand: str | None = None,
    in_stock: bool = False,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
    storefront: Annotated[str | None, Query(description="A storefront key")] = None,
) -> dict[str, Any]:
    """Catalogue items with live stock; filter by text, category, brand, availability and
    storefront (only SKUs in its categories)."""
    front = storefront_param(storefront)

    def build() -> dict[str, Any]:
        stock = runtime.store.stock_snapshot()
        rows = []
        for sku in runtime.world.catalogue.skus:
            if front is not None and not sku_in_storefront(sku, front):
                continue
            if category and sku.category != category:
                continue
            if brand and sku.brand.casefold() != brand.casefold():
                continue
            if not sku_matches(sku, q):
                continue
            level = stock.get(sku.sku_id)
            if in_stock and (level is None or level.available_pieces == 0):
                continue
            rows.append(sku_view(sku, level, runtime.world))
        return {
            "total": len(rows),
            "limit": limit,
            "offset": offset,
            "items": rows[offset : offset + limit],
        }

    return await run_in_threadpool(build)


@router.get("/catalogue/{sku_id}")
async def get_sku(sku_id: str, runtime: RuntimeDep) -> dict[str, Any]:
    """One catalogue item with stock, list prices, slabs and MOQ."""
    sku = runtime.world.catalogue.by_id().get(sku_id)
    if sku is None:
        raise HTTPException(status_code=404, detail="No such SKU")
    stock = await run_in_threadpool(runtime.store.stock_snapshot)
    return sku_view(sku, stock.get(sku_id), runtime.world, with_prices=True)


@router.get("/stock")
async def get_stock(
    runtime: RuntimeDep,
    low_only: bool = False,
    storefront: Annotated[str | None, Query(description="A storefront key")] = None,
) -> dict[str, Any]:
    """Stock per SKU; ``low_only`` keeps items with less than one case available, and
    ``storefront`` keeps the SKUs in that storefront's categories."""
    front = storefront_param(storefront)

    def build() -> dict[str, Any]:
        stock = runtime.store.stock_snapshot()
        rows = []
        for sku in runtime.world.catalogue.skus:
            if front is not None and not sku_in_storefront(sku, front):
                continue
            level = stock.get(sku.sku_id)
            view = stock_view(level)
            view["low"] = view["available_pieces"] < sku.pieces_per_case
            if low_only and not view["low"]:
                continue
            rows.append({"sku_id": sku.sku_id, "name": sku.name, **view})
        return {"total": len(rows), "items": rows}

    return await run_in_threadpool(build)
