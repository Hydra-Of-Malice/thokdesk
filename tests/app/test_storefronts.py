"""Storefronts as a filter: which orders belong to which storefront, and the API and store that
serve it."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from tests.app.support import WebClient
from tests.app.test_demo_menu import REAL_OWNER, buy, second_order
from thokdesk.app.main import create_app
from thokdesk.app.runtime import Runtime, build_runtime
from thokdesk.app.storefronts import (
    STOREFRONTS,
    filter_orders_by_storefront,
    sku_in_storefront,
    storefront_by_key,
    storefronts_of,
)
from thokdesk.config import Settings
from thokdesk.domain.world import World

OTHER_BUYER = "919833333333"


@pytest.fixture
def rt(settings: Settings, world: World) -> Iterator[Runtime]:
    values: dict[str, Any] = {
        "guest_demo": True,
        "thokdesk_shared_number": True,
        "guest_greetings": "hi,hello",
        "owner_wa_id": REAL_OWNER,
        "public_base_url": "https://desk.example",
    }
    runtime = build_runtime(settings.model_copy(update=values), world=world, whatsapp=None)
    yield runtime
    runtime.store.close()


@pytest.fixture
def web(rt: Runtime) -> Iterator[WebClient]:
    with WebClient(create_app(rt.settings, runtime=rt)) as client:
        yield client


def test_helpers_know_the_storefronts(world: World) -> None:
    assert storefront_by_key("sharma") is STOREFRONTS[0]
    assert storefront_by_key("nope") is None and storefront_by_key(None) is None
    sharma = STOREFRONTS[0]
    in_sharma = [s for s in world.catalogue.skus if sku_in_storefront(s, sharma)]
    assert in_sharma and all(s.category in sharma.categories for s in in_sharma)


def test_recorded_storefront_wins(rt: Runtime) -> None:
    order_id, _ = buy(rt)  # a Sharma order
    order = rt.store.get_order(order_id)
    assert order is not None
    assert storefronts_of(order, rt.world, "gupta") == {"gupta"}
    assert storefronts_of(order, rt.world, "unknown") == storefronts_of(order, rt.world, None)


def test_category_derived_when_nothing_is_recorded(rt: Runtime) -> None:
    order_id, _ = buy(rt)
    order = rt.store.get_order(order_id)
    assert order is not None
    assert storefronts_of(order, rt.world, None) == {"sharma"}


def test_a_mixed_order_belongs_to_two_storefronts(rt: Runtime) -> None:
    order_id, _ = buy(rt)
    order = rt.store.get_order(order_id)
    assert order is not None
    gupta_sku = next(s for s in rt.world.catalogue.skus if sku_in_storefront(s, STOREFRONTS[1]))
    extra = order.lines[0].model_copy(update={"sku_id": gupta_sku.sku_id, "match": None})
    mixed = order.model_copy(update={"lines": [*order.lines, extra]})
    assert storefronts_of(mixed, rt.world, None) == {"sharma", "gupta"}


def test_a_line_without_a_sku_is_ignored(rt: Runtime) -> None:
    order_id, _ = buy(rt)
    order = rt.store.get_order(order_id)
    assert order is not None
    blank = [ln.model_copy(update={"sku_id": None, "match": None}) for ln in order.lines]
    assert storefronts_of(order.model_copy(update={"lines": blank}), rt.world, None) == set()
    unknown = [ln.model_copy(update={"sku_id": "NO-SUCH", "match": None}) for ln in order.lines]
    assert storefronts_of(order.model_copy(update={"lines": unknown}), rt.world, None) == set()


def test_the_record_survives_a_restart(rt: Runtime, settings: Settings, world: World) -> None:
    order_id, _ = buy(rt)
    assert rt.store.order_storefront(order_id) == "sharma"
    assert rt.store.order_storefronts([order_id, "TD-NONE"]) == {order_id: "sharma"}
    rt.store.set_order_storefront(order_id, "sharma")  # a second write updates, not fails
    values: dict[str, Any] = {
        "guest_demo": True,
        "thokdesk_shared_number": True,
        "guest_greetings": "hi,hello",
        "owner_wa_id": REAL_OWNER,
    }
    again = build_runtime(settings.model_copy(update=values), world=world, whatsapp=None)
    try:
        assert again.store.order_storefront(order_id) == "sharma"
        again.pipeline.menu.forget("919812345678")  # the buyer's session is gone
        assert again.pipeline.menu.shop_of(order_id) == STOREFRONTS[0].name
    finally:
        again.store.close()


def test_orders_api_filters_and_counts(rt: Runtime, web: WebClient) -> None:
    sharma_id, _ = buy(rt)
    gupta_id = second_order(rt, "2", "1 x 1", OTHER_BUYER)
    body = web.get("/api/v1/orders", params={"storefront": "sharma"}).json()
    ids = [r["order_id"] for r in body["items"]]
    assert sharma_id in ids and gupta_id not in ids
    assert body["total"] == len(ids)
    for row in body["items"]:
        assert "Sharma Wholesale Mart" in row["storefronts"]
    expected = {
        o.order_id
        for o in filter_orders_by_storefront(
            rt.store.list_orders(None, None), "sharma", rt.world, rt.store
        )
    }
    assert set(ids) == expected
    paged = web.get("/api/v1/orders", params={"storefront": "sharma", "limit": 1}).json()
    assert paged["total"] == len(ids) and len(paged["items"]) == 1
    assert web.get("/api/v1/orders", params={"storefront": "nope"}).status_code == 422
    everything = web.get("/api/v1/orders").json()
    assert everything["total"] >= body["total"]
    gupta_row = next(r for r in everything["items"] if r["order_id"] == gupta_id)
    assert gupta_row["storefronts"] == ["Gupta Kirana Traders"]


def test_queue_stock_and_catalogue_follow_the_storefront(rt: Runtime, web: WebClient) -> None:
    sharma_id, _ = buy(rt)
    gupta_id = second_order(rt, "2", "1 x 1", OTHER_BUYER)
    queue = web.get("/api/v1/queue", params={"storefront": "gupta"}).json()
    ids = {r["order_id"] for r in queue["items"]}
    assert gupta_id in ids and sharma_id not in ids and queue["total"] == len(ids)
    assert web.get("/api/v1/queue", params={"storefront": "nope"}).status_code == 422

    sharma = STOREFRONTS[0]
    names = {s.sku_id for s in rt.world.catalogue.skus if sku_in_storefront(s, sharma)}
    stock = web.get("/api/v1/stock", params={"storefront": "sharma"}).json()
    assert stock["total"] == len(names) and {r["sku_id"] for r in stock["items"]} == names
    catalogue = web.get("/api/v1/catalogue", params={"storefront": "sharma", "limit": 200}).json()
    assert catalogue["total"] == len(names)
    assert web.get("/api/v1/stock", params={"storefront": "nope"}).status_code == 422


def test_stats_follow_the_storefront(rt: Runtime, web: WebClient) -> None:
    buy(rt)
    second_order(rt, "2", "1 x 1", OTHER_BUYER)
    whole = web.get("/api/v1/stats").json()
    part = web.get("/api/v1/stats", params={"storefront": "sharma"}).json()
    assert part["orders"]["total"] < whole["orders"]["total"]
    assert part["orders"]["total"] >= 1
    assert web.get("/api/v1/stats", params={"storefront": "nope"}).status_code == 422
    assert (
        part["value"]["awaiting_approval"]["paise"] <= whole["value"]["awaiting_approval"]["paise"]
    )


def test_seller_view_filters_guest_orders(rt: Runtime, web: WebClient) -> None:
    sharma_id, _ = buy(rt)
    gupta_id = second_order(rt, "2", "1 x 1", OTHER_BUYER)
    body = web.get("/api/v1/marketplace/seller", params={"storefront": "gupta"}).json()
    ids = [r["order_id"] for r in body["waiting"]]
    assert ids == [gupta_id] and sharma_id not in ids
    assert body["waiting"][0]["storefront"] == "Gupta Kirana Traders"
    assert body["waiting"][0]["storefronts"] == ["Gupta Kirana Traders"]
    assert web.get("/api/v1/marketplace/seller", params={"storefront": "nope"}).status_code == 422


def test_meta_lists_the_storefronts(web: WebClient) -> None:
    body = web.get("/api/v1/meta").json()
    assert body["distributor"]
    assert [s["key"] for s in body["storefronts"]] == [f.key for f in STOREFRONTS]
    assert body["storefronts"][0] == {
        "key": "sharma",
        "name": STOREFRONTS[0].name,
        "blurb": STOREFRONTS[0].blurb,
    }
