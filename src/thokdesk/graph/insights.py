"""Deterministic sales insights computed over either backend's graph snapshot."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Literal

from thokdesk.graph.base import Product, Purchase, Shop, Snapshot

ShareBy = Literal["brand", "category"]


@dataclass(frozen=True)
class Together:
    """A product that shares buyers with the queried SKU."""

    sku_id: str
    name: str
    shops_buying_both: int
    lift: float


@dataclass(frozen=True)
class Recommendation:
    """A product bought by shops in the target shop's area and tier."""

    sku_id: str
    name: str
    similar_shops: int
    reason: str


@dataclass(frozen=True)
class Dormant:
    """A previously active shop and its typical purchases."""

    shop: Shop
    last_on: date
    days_since_purchase: int
    usual_items: tuple[Purchase, ...]


@dataclass(frozen=True)
class Share:
    """One brand or category's sales and fraction of sales value in an area."""

    area: str
    name: str
    pieces: int
    value_paise: int
    share: float


class Insights:
    """Query the shop and SKU adjacency of a graph snapshot."""

    def __init__(self, snapshot: Snapshot) -> None:
        self._shops = {shop.customer_id: shop for shop in snapshot.shops}
        self.products: dict[str, Product] = {sku.sku_id: sku for sku in snapshot.products}
        self._by_shop: dict[str, dict[str, Purchase]] = defaultdict(dict)
        for purchase in snapshot.purchases:
            self._by_shop[purchase.customer_id][purchase.sku_id] = purchase

    def together(self, sku_id: str) -> list[Together]:
        """Rank co-purchases by shop-level lift, then shared buyer count and SKU ID."""
        buyers: Counter[str] = Counter()
        shared: Counter[str] = Counter()
        for purchases in self._by_shop.values():
            buyers.update(purchases.keys())
            if sku_id in purchases:
                shared.update(related_id for related_id in purchases if related_id != sku_id)
        return sorted(
            (
                Together(
                    related_id,
                    self.products[related_id].name,
                    count,
                    count * len(self._by_shop) / (buyers[sku_id] * buyers[related_id]),
                )
                for related_id, count in shared.items()
            ),
            key=lambda row: (-row.lift, -row.shops_buying_both, row.sku_id),
        )

    def recommendations(self, customer_id: str) -> list[Recommendation]:
        """Rank untried products by the number of peer shops that purchase them."""
        shop = self._shops[customer_id]
        own = self._by_shop.get(customer_id, {})
        counts: Counter[str] = Counter()
        for peer in self._shops.values():
            if peer.customer_id != customer_id and (peer.area, peer.tier) == (shop.area, shop.tier):
                counts.update(
                    sku for sku in self._by_shop.get(peer.customer_id, {}) if sku not in own
                )
        return [
            Recommendation(
                sku_id,
                self.products[sku_id].name,
                count,
                f"Bought by {count} other {shop.tier} "
                f"{'shop' if count == 1 else 'shops'} in {shop.area}",
            )
            for sku_id, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))
        ]

    def dormant(self, today: date, days: int) -> list[Dormant]:
        """Return shops whose latest purchase was at least the given number of days ago."""
        rows = []
        for customer_id, purchases in self._by_shop.items():
            last_on = max(purchase.last_on for purchase in purchases.values())
            age = (today - last_on).days
            if age >= days:
                usual = tuple(sorted(purchases.values(), key=lambda p: (-p.times, p.sku_id)))
                rows.append(Dormant(self._shops[customer_id], last_on, age, usual))
        return sorted(rows, key=lambda row: (row.last_on, row.shop.customer_id))

    def share(self, by: ShareBy, area: str | None = None) -> list[Share]:
        """Return groups ordered by area, descending sales value, and group name."""
        pieces: Counter[tuple[str, str]] = Counter()
        values: Counter[tuple[str, str]] = Counter()
        area_totals: Counter[str] = Counter()
        for customer_id, purchases in self._by_shop.items():
            shop_area = self._shops[customer_id].area
            if area is not None and shop_area != area:
                continue
            for purchase in purchases.values():
                product = self.products[purchase.sku_id]
                group = product.brand if by == "brand" else product.category
                pieces[shop_area, group] += purchase.pieces
                values[shop_area, group] += purchase.value_paise
                area_totals[shop_area] += purchase.value_paise
        return [
            Share(
                place,
                group,
                pieces[place, group],
                value,
                value / area_totals[place] if area_totals[place] else 0.0,
            )
            for (place, group), value in sorted(
                values.items(), key=lambda item: (item[0][0], -item[1], item[0][1])
            )
        ]
