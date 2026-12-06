"""Owner-only JSON routes for the purchase graph."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool

from thokdesk.app.api_views import money
from thokdesk.app.runtime import Runtime
from thokdesk.app.security import require_owner
from thokdesk.app.web import get_runtime
from thokdesk.graph.insights import Insights, ShareBy

log = logging.getLogger(__name__)

router = APIRouter(
    prefix="/api/v1/insights", tags=["insights"], dependencies=[Depends(require_owner)]
)
RuntimeDep = Annotated[Runtime, Depends(get_runtime)]


async def _graph_work[T](operation: Callable[[], T]) -> T:
    try:
        return await run_in_threadpool(operation)
    except Exception as exc:
        log.exception("purchase graph request failed")
        raise HTTPException(status_code=503, detail="Purchase graph unavailable") from exc


def _items(items: list[dict[str, Any]]) -> dict[str, Any]:
    return {"total": len(items), "items": items}


@router.get("/together/{sku_id}")
async def together(sku_id: str, runtime: RuntimeDep) -> dict[str, Any]:
    """Find other products bought by shops that buy this SKU."""
    if sku_id not in runtime.world.catalogue.by_id():
        raise HTTPException(status_code=404, detail="No such SKU")

    def build() -> dict[str, Any]:
        insights = Insights(runtime.graph.snapshot())
        return {"sku_id": sku_id, **_items([asdict(row) for row in insights.together(sku_id)])}

    return await _graph_work(build)


@router.get("/recommendations/{customer_id}")
async def recommendations(customer_id: str, runtime: RuntimeDep) -> dict[str, Any]:
    """Find untried products popular with shops in the same area and tier."""
    if all(shop.customer_id != customer_id for shop in runtime.world.customers):
        raise HTTPException(status_code=404, detail="No such customer")

    def build() -> dict[str, Any]:
        insights = Insights(runtime.graph.snapshot())
        rows = [asdict(row) for row in insights.recommendations(customer_id)]
        return {"customer_id": customer_id, **_items(rows)}

    return await _graph_work(build)


@router.get("/dormant")
async def dormant(runtime: RuntimeDep, days: Annotated[int, Query(ge=1)] = 30) -> dict[str, Any]:
    """Find previous buyers whose last purchase was at least ``days`` ago."""

    def build() -> dict[str, Any]:
        insights = Insights(runtime.graph.snapshot())
        today = runtime.world.today
        rows = [
            {
                **asdict(row.shop),
                "last_on": row.last_on.isoformat(),
                "days_since_purchase": row.days_since_purchase,
                "usual_items": [
                    {
                        "sku_id": item.sku_id,
                        "name": insights.products[item.sku_id].name,
                        "times": item.times,
                        "pieces": item.pieces,
                    }
                    for item in row.usual_items
                ],
            }
            for row in insights.dormant(today, days)
        ]
        return {"as_of": today.isoformat(), "days": days, **_items(rows)}

    return await _graph_work(build)


@router.get("/share")
async def share(runtime: RuntimeDep, by: ShareBy, area: str | None = None) -> dict[str, Any]:
    """Show sales value shares by brand or category for one area or each area."""
    area = area or None

    def build() -> dict[str, Any]:
        insights = Insights(runtime.graph.snapshot())
        rows = [
            {
                "area": row.area,
                "name": row.name,
                "pieces": row.pieces,
                "value": money(row.value_paise),
                "share": row.share,
            }
            for row in insights.share(by, area)
        ]
        return {"by": by, "area": area, **_items(rows)}

    return await _graph_work(build)


@router.post("/resync")
async def resync(runtime: RuntimeDep) -> dict[str, int]:
    """Rebuild the purchase graph and report its node and purchase edge counts."""
    snapshot = await _graph_work(runtime.resync_graph)
    return {
        "shops": len(snapshot.shops),
        "skus": len(snapshot.products),
        "purchases": len(snapshot.purchases),
    }
