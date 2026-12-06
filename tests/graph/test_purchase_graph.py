"""Purchase graph aggregation, ranking rules and backend parity."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from thokdesk.config import Settings
from thokdesk.domain.enums import InputKind, Language, LineStatus, OrderStatus, PriceBasis, UnitKind
from thokdesk.domain.orders import Order, OrderLine, OrderLineDraft
from thokdesk.domain.pricing import LineQuote
from thokdesk.domain.world import World
from thokdesk.graph import MemoryGraph, Neo4jGraph, resync, upsert_approved_order
from thokdesk.graph.base import Purchase, Snapshot
from thokdesk.graph.insights import Insights, Share
from thokdesk.orders import Store


def _order(world: World) -> Order:
    def line(n: int, sku_id: str, pieces: int, value: int) -> OrderLine:
        return OrderLine(
            line_no=n,
            sku_id=sku_id,
            draft=OrderLineDraft(raw_text=sku_id, product_text=sku_id),
            qty_pieces=20,
            filled_pieces=pieces,
            quote=LineQuote(
                sku_id=sku_id,
                unit=UnitKind.PIECE,
                qty=pieces,
                unit_price_paise=value // max(1, pieces),
                line_total_paise=value,
                basis=PriceBasis.LIST_PRICE,
            ),
        )

    return Order(
        order_id="approved",
        customer_id="A",
        input_kind=InputKind.TEXT,
        language=Language.ENGLISH,
        status=OrderStatus.APPROVED,
        created_at=datetime.combine(world.today - timedelta(days=3), datetime.min.time(), UTC),
        updated_at=datetime.combine(world.today, datetime.min.time(), UTC),
        lines=[
            line(1, "b", 2, 274),
            line(2, "b", 1, 141),
            line(3, "c", 0, 0),
            line(4, "d", 8, 3200).model_copy(update={"status": LineStatus.REMOVED}),
        ],
    )


def test_memory_insights(shop_world: World, store: Store) -> None:
    """Lift, peer matching, dormancy and monetary share all use purchase edges."""
    graph = MemoryGraph()
    resync(graph, shop_world, store)
    insights = Insights(graph.snapshot())

    together = insights.together("a")
    assert [(row.sku_id, row.shops_buying_both) for row in together] == [("c", 1), ("b", 2)]
    assert [row.lift for row in together] == pytest.approx([5 / 3, 10 / 9])
    assert insights.together("d") == []

    recommendations = insights.recommendations("A")
    assert [(row.sku_id, row.similar_shops) for row in recommendations] == [("b", 1), ("c", 1)]
    assert recommendations[0].reason == "Bought by 1 other retailer shop in North"
    assert {row.sku_id for row in insights.recommendations("F")} == {"a", "b", "c"}

    dormant = insights.dormant(shop_world.today, 30)
    assert [(row.shop.customer_id, row.days_since_purchase) for row in dormant] == [
        ("C", 40),
        ("A", 30),
    ]
    assert [item.sku_id for item in dormant[0].usual_items] == ["b", "a"]
    assert insights.share("brand", "North") == [
        Share("North", "Red", 16, 2400, 0.6),
        Share("North", "Blue", 8, 1600, 0.4),
    ]
    assert [(row.area, row.name, row.value_paise) for row in insights.share("category")] == [
        ("North", "Shelf", 2800),
        ("North", "Drinks", 1200),
        ("South", "Shelf", 900),
        ("South", "Drinks", 800),
    ]
    assert insights.share("brand", "Other") == []


def test_resync_and_incremental_approval(shop_world: World, store: Store) -> None:
    """Incremental updates agree with full resync and use only currently approved fills."""
    graph = MemoryGraph()
    seed = resync(graph, shop_world, store)

    order = _order(shop_world)
    pending = order.model_copy(
        update={"order_id": "pending", "status": OrderStatus.AWAITING_OWNER_APPROVAL}
    )
    store.save_order(pending)
    upsert_approved_order(graph, shop_world, store, pending)
    assert graph.snapshot() == seed

    store.save_order(order)
    upsert_approved_order(graph, shop_world, store, order)
    incremental = graph.snapshot()
    upsert_approved_order(graph, shop_world, store, order)
    assert graph.snapshot() == incremental
    actual = [row for row in incremental.purchases if row.customer_id == "A" and row.sku_id != "a"]
    assert actual == [Purchase("A", "b", 1, 3, 415, shop_world.today)]
    assert set(resync(graph, shop_world, store).purchases) == set(incremental.purchases)
    insights = Insights(graph.snapshot())
    assert [row.sku_id for row in insights.recommendations("A")] == ["c"]
    assert [row.shop.customer_id for row in insights.dormant(shop_world.today, 30)] == ["C"]

    store.save_order(order.model_copy(update={"status": OrderStatus.CANCELLED, "version": 2}))
    assert resync(graph, shop_world, store) == seed


def test_resync_reads_more_than_one_default_page(shop_world: World, store: Store) -> None:
    """The graph accounts for every approved order, including older records."""
    order = _order(shop_world)
    for n in range(101):
        store.save_order(order.model_copy(update={"order_id": f"order-{n}"}))
    snapshot = resync(MemoryGraph(), shop_world, store)
    assert Purchase("A", "b", 101, 303, 41915, shop_world.today) in snapshot.purchases


@pytest.mark.live
def test_neo4j_matches_memory(shop_world: World, store: Store) -> None:
    """Compare a populated Neo4j graph with memory through writes and a full rebuild."""
    settings = Settings(_env_file=None)
    if not settings.neo4j_uri:
        pytest.skip("NEO4J_URI is unset")

    neo = Neo4jGraph(
        settings.neo4j_uri,
        user=settings.neo4j_user,
        password=settings.neo4j_password,
        database=settings.neo4j_database,
        graph_id=f"test-{uuid4()}",
    )
    memory = MemoryGraph()
    try:
        resync(neo, shop_world, store)
        resync(memory, shop_world, store)
        order = _order(shop_world)
        store.save_order(order)
        for _ in range(2):
            upsert_approved_order(neo, shop_world, store, order)
            upsert_approved_order(memory, shop_world, store, order)

        actual, expected = neo.snapshot(), memory.snapshot()
        assert set(actual.shops) == set(expected.shops)
        assert set(actual.products) == set(expected.products)
        assert set(actual.purchases) == set(expected.purchases)
        actual_insights, expected_insights = Insights(actual), Insights(expected)
        assert actual_insights.together("a") == expected_insights.together("a")
        assert actual_insights.recommendations("A") == expected_insights.recommendations("A")
        assert actual_insights.dormant(shop_world.today, 30) == expected_insights.dormant(
            shop_world.today, 30
        )
        assert actual_insights.share("brand") == expected_insights.share("brand")
        resync(neo, shop_world, store)
        assert set(neo.snapshot().purchases) == set(expected.purchases)
    finally:
        try:
            neo.replace(Snapshot())
        finally:
            neo.close()


@pytest.mark.parametrize("status", [OrderStatus.DISPATCHED, OrderStatus.DELIVERED])
def test_shipped_orders_stay_in_the_graph(
    shop_world: World, store: Store, status: OrderStatus
) -> None:
    """An approved order that was dispatched or delivered still counts as a purchase."""
    approved = _order(shop_world)
    store.save_order(approved.model_copy(update={"status": status, "version": 2}))
    shipped, booked = MemoryGraph(), MemoryGraph()
    resync(shipped, shop_world, store)
    store_two = Store("sqlite://")
    store_two.create_all()
    store_two.save_order(approved)
    resync(booked, shop_world, store_two)
    assert shipped.snapshot().purchases == booked.snapshot().purchases
    store_two.close()
