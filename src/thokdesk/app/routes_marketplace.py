"""JSON API for the website's buyer and seller pages, over the same demo menu as WhatsApp.

* ``GET /api/v1/marketplace/storefronts``: the demo storefronts (``app.demo_menu``) with the
  numbered items a buyer sees on WhatsApp, each priced for one case by the price engine for a
  new guest shop. The numbers match the WhatsApp menu, so a list built on the website can be
  sent as is ("1 x 2, 3 x 1").
* ``GET /api/v1/marketplace/seller``: the guest demo orders waiting for the seller, each with
  the storefront it was placed at and its open actions, plus the latest decided guest orders.
  Decisions go through ``POST /api/v1/orders/{id}/decision`` like the console's.

Read-only, and only guest demo orders: a registered shop's order never shows on these pages.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from fastapi.concurrency import run_in_threadpool

from thokdesk.app.api_views import money, order_summary
from thokdesk.app.demo_menu import STOREFRONTS, shop_items
from thokdesk.app.guests import GUEST_AREA
from thokdesk.app.runtime import Runtime
from thokdesk.app.security import require_owner
from thokdesk.app.storefronts import filter_orders_by_storefront, storefront_param
from thokdesk.app.views import order_actions
from thokdesk.app.web import get_runtime
from thokdesk.domain.customers import Customer
from thokdesk.domain.enums import CustomerTier, Language, OrderStatus

router = APIRouter(
    prefix="/api/v1/marketplace", tags=["marketplace"], dependencies=[Depends(require_owner)]
)
RuntimeDep = Annotated[Runtime, Depends(get_runtime)]

WAITING = (OrderStatus.AWAITING_OWNER_APPROVAL, OrderStatus.HELD)
DECIDED = (
    OrderStatus.APPROVED,
    OrderStatus.REJECTED,
    OrderStatus.DISPATCHED,
    OrderStatus.DELIVERED,
)
RECENT_DECIDED = 8
PREVIEW_ID = "GUEST-PREVIEW"


def preview_shop(runtime: Runtime) -> Customer:
    """A stand-in for a new guest shop, priced exactly like one: the retail price list, the
    retailer tier and the guest credit limit. Never stored."""
    lists = runtime.world.price_book.price_lists
    retail = next((p for p in lists if "retail" in p.price_list_id.lower()), None)
    price_list_id = (retail or lists[0]).price_list_id if lists else ""
    return Customer(
        customer_id=PREVIEW_ID,
        shop_name="Demo shop",
        wa_id="0",
        area=GUEST_AREA,
        tier=CustomerTier.RETAILER,
        preferred_language=Language.ENGLISH,
        price_list_id=price_list_id,
        credit_limit_paise=runtime.settings.guest_credit_limit_paise,
        credit_days=14,
    )


def storefronts_view(runtime: Runtime) -> dict[str, Any]:
    shop = preview_shop(runtime)
    engine = runtime.pipeline.engine
    fronts = []
    for number, front in enumerate(STOREFRONTS, start=1):
        items = shop_items(front, runtime.world, engine, shop)
        fronts.append(
            {
                "number": number,
                "key": front.key,
                "name": front.name,
                "blurb": front.blurb,
                "items": [
                    {
                        "number": item.number,
                        "sku_id": item.sku_id,
                        "name": item.name,
                        "pieces_per_case": item.pieces_per_case,
                        "case_price": money(item.case_price_paise),
                    }
                    for item in items
                ],
            }
        )
    settings = runtime.settings
    return {
        "menu_on": runtime.pipeline.menu_on,
        "seller_code": settings.demo_seller_code,
        "seller_session_hours": settings.seller_session_hours,
        "storefronts": fronts,
    }


def seller_view(runtime: Runtime, storefront: str | None = None) -> dict[str, Any]:
    """The seller page's orders; with a storefront key, only the guest orders that belong to it."""
    pipeline, world = runtime.pipeline, runtime.world
    menu = pipeline.menu

    def row(order: Any, *, actions: bool) -> dict[str, Any]:
        out = order_summary(order, world, runtime.store.order_storefront(order.order_id))
        out["storefront"] = menu.shop_of(order.order_id) if menu is not None else None
        if actions:
            out["actions"] = [
                {"decision": a["route"], "target": a["target"], "label": a["label"]}
                for a in order_actions(order, pipeline.secret)
            ]
        return out

    waiting = [
        o
        for o in runtime.store.list_orders(statuses=WAITING, limit=None)
        if pipeline.is_guest_order(o)
    ]
    decided = [
        o
        for o in runtime.store.list_orders(statuses=DECIDED, limit=200)
        if pipeline.is_guest_order(o)
    ]
    waiting = filter_orders_by_storefront(waiting, storefront, world, runtime.store)
    decided = filter_orders_by_storefront(decided, storefront, world, runtime.store)[
        :RECENT_DECIDED
    ]
    return {
        "storefronts": [f.name for f in STOREFRONTS],
        "waiting": [row(o, actions=True) for o in waiting],
        "decided": [row(o, actions=False) for o in decided],
    }


@router.get("/storefronts")
async def storefronts(runtime: RuntimeDep) -> dict[str, Any]:
    """The demo storefronts and their numbered, priced items, as on WhatsApp."""
    return await run_in_threadpool(storefronts_view, runtime)


@router.get("/seller")
async def seller(
    runtime: RuntimeDep,
    storefront: Annotated[str | None, Query(description="A storefront key")] = None,
) -> dict[str, Any]:
    """Guest demo orders waiting for the seller, and the latest ones decided. With
    ``storefront``, only the orders that belong to it."""
    front = storefront_param(storefront)
    return await run_in_threadpool(seller_view, runtime, front.key if front else None)
