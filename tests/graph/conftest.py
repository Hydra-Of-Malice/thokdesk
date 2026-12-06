"""A small purchase world shared by the offline and Neo4j graph tests."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta

import pytest

from thokdesk.domain.catalogue import Catalogue, Sku
from thokdesk.domain.customers import Customer, CustomerHistory, PurchaseHistoryItem
from thokdesk.domain.enums import CustomerTier, UnitKind
from thokdesk.domain.pricing import PriceBook, PriceList, PriceListEntry
from thokdesk.domain.world import World
from thokdesk.orders import Store


@pytest.fixture
def shop_world() -> World:
    """Six shops, four items and a mix of sales patterns."""
    today = date(2026, 12, 7)
    shops = [
        Customer(
            customer_id=shop_id,
            shop_name=f"Shop {shop_id}",
            wa_id=shop_id,
            area=area,
            tier=tier,
            price_list_id="standard",
            credit_limit_paise=0,
            credit_days=0,
        )
        for shop_id, area, tier in [
            ("A", "North", CustomerTier.RETAILER),
            ("B", "North", CustomerTier.RETAILER),
            ("C", "South", CustomerTier.RETAILER),
            ("D", "North", CustomerTier.WHOLESALER),
            ("E", "South", CustomerTier.RETAILER),
            ("F", "North", CustomerTier.RETAILER),
        ]
    ]
    skus = [
        Sku(
            sku_id=sku_id,
            name=f"Item {sku_id}",
            brand=brand,
            category=category,
            pack_size="1 piece",
            mrp_paise=500,
            pieces_per_case=10,
            hsn="0000",
            gst_bp=500,
        )
        for sku_id, brand, category in [
            ("a", "Red", "Shelf"),
            ("b", "Blue", "Shelf"),
            ("c", "Red", "Drinks"),
            ("d", "Blue", "Drinks"),
        ]
    ]
    history_rows = {
        "A": [("a", 2, 3, 30)],
        "B": [("a", 3, 2, 5), ("b", 1, 4, 10), ("c", 4, 1, 35)],
        "C": [("a", 1, 1, 40), ("b", 2, 2, 40)],
        "D": [("b", 1, 4, 1)],
        "E": [("d", 1, 2, 10)],
    }
    return World(
        distributor_name="Test Distributor",
        today=today,
        customers=shops,
        catalogue=Catalogue(skus=skus),
        stock=[],
        price_book=PriceBook(
            price_lists=[
                PriceList(
                    price_list_id="standard",
                    name="Standard",
                    entries=[
                        PriceListEntry(sku_id=sku.sku_id, unit=UnitKind.PIECE, price_paise=price)
                        for sku, price in zip(skus, [100, 200, 300, 400], strict=True)
                    ],
                )
            ]
        ),
        histories=[
            CustomerHistory(
                customer_id=shop_id,
                items={
                    sku: PurchaseHistoryItem(
                        sku_id=sku,
                        times_ordered=times,
                        median_qty_pieces=median,
                        max_qty_pieces=median * 2,
                        last_ordered_on=today - timedelta(days=age),
                    )
                    for sku, times, median, age in rows
                },
            )
            for shop_id, rows in history_rows.items()
        ],
    )


@pytest.fixture
def store() -> Iterator[Store]:
    """An empty SQLite order store."""
    store = Store("sqlite:///:memory:")
    store.create_all()
    yield store
    store.close()
