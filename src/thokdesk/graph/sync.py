"""Project seed history and persisted approved orders into purchase edges."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import replace
from typing import TYPE_CHECKING

from thokdesk.domain.customers import CustomerHistory
from thokdesk.domain.enums import LineStatus, OrderStatus, UnitKind
from thokdesk.domain.orders import Order
from thokdesk.domain.world import World
from thokdesk.graph.base import Product, Purchase, PurchaseGraph, Shop, Snapshot

if TYPE_CHECKING:
    from thokdesk.orders import Store

BOOKED = frozenset({OrderStatus.APPROVED, OrderStatus.DISPATCHED, OrderStatus.DELIVERED})
"""Owner-approved orders count as purchases whether or not they have shipped yet."""


def resync(graph: PurchaseGraph, world: World, store: Store) -> Snapshot:
    """Rebuild the graph from all seed data and every approved (or shipped) order."""
    orders = store.list_orders(None, limit=None, statuses=BOOKED)
    snapshot = Snapshot(
        shops=tuple(
            Shop(c.customer_id, c.shop_name, c.area, c.tier.value) for c in world.customers
        ),
        products=tuple(
            Product(s.sku_id, s.name, s.brand, s.category) for s in world.catalogue.skus
        ),
        purchases=_purchases(world, world.histories, orders),
    )
    graph.replace(snapshot)
    return snapshot


def upsert_approved_order(graph: PurchaseGraph, world: World, store: Store, order: Order) -> None:
    """Refresh one shop after saving an approved order, with repeatable totals on retry."""
    if order.status not in BOOKED:
        return
    customer_id = order.customer_id
    if all(c.customer_id != customer_id for c in world.customers):
        return
    orders = store.list_orders(None, limit=None, customer_id=customer_id, statuses=BOOKED)
    graph.replace_purchases(customer_id, _purchases(world, [world.history(customer_id)], orders))


def _purchases(
    world: World, histories: Sequence[CustomerHistory], orders: Iterable[Order]
) -> tuple[Purchase, ...]:
    skus = world.catalogue.by_id()
    customers = {customer.customer_id: customer for customer in world.customers}
    piece_prices = {
        (price_list.price_list_id, entry.sku_id): entry.price_paise
        for price_list in world.price_book.price_lists
        for entry in price_list.entries
        if entry.unit is UnitKind.PIECE
    }
    totals: dict[tuple[str, str], Purchase] = {}
    for history in histories:
        customer = customers.get(history.customer_id)
        if customer is None:
            continue
        for item in history.items.values():
            sku = skus.get(item.sku_id)
            if sku is None or item.times_ordered <= 0 or item.median_qty_pieces <= 0:
                continue
            pieces = item.times_ordered * item.median_qty_pieces
            per_piece = piece_prices.get((customer.price_list_id, sku.sku_id), sku.mrp_paise)
            totals[customer.customer_id, sku.sku_id] = Purchase(
                customer.customer_id,
                sku.sku_id,
                item.times_ordered,
                pieces,
                pieces * per_piece,
                item.last_ordered_on,
            )

    for order in orders:
        if order.customer_id not in customers:
            continue
        # Multiple lines for one SKU count as one purchase on that order.
        per_sku: dict[str, tuple[int, int]] = {}
        for line in order.lines:
            sku_id = line.sku_id
            filled = line.filled_pieces or 0
            if (
                sku_id is None
                or sku_id not in skus
                or line.status is LineStatus.REMOVED
                or filled <= 0
            ):
                continue
            pieces, value = per_sku.get(sku_id, (0, 0))
            per_sku[sku_id] = (
                pieces + filled,
                value + (line.quote.line_total_paise if line.quote else 0),
            )

        for sku_id, (pieces, value) in per_sku.items():
            key = (order.customer_id, sku_id)
            last_on = order.updated_at.date()
            prior = totals.get(key)
            if prior is None:
                totals[key] = Purchase(order.customer_id, sku_id, 1, pieces, value, last_on)
            else:
                totals[key] = replace(
                    prior,
                    times=prior.times + 1,
                    pieces=prior.pieces + pieces,
                    value_paise=prior.value_paise + value,
                    last_on=max(prior.last_on, last_on),
                )
    return tuple(totals.values())
