"""The demo storefronts and which of them an order belongs to.

A storefront is a view of the one distributor catalogue: a name and a set of categories. An order
belongs to a storefront when the storefront was recorded for it (a guest ordered after picking it
on WhatsApp), else when at least one of its lines has a SKU whose category is in the storefront's
categories. A mixed order can belong to two storefronts; each seller sees the orders that hold its
goods. Lines with no matched SKU are ignored.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from fastapi import HTTPException

if TYPE_CHECKING:
    from collections.abc import Iterable

    from thokdesk.domain.catalogue import Sku
    from thokdesk.domain.orders import Order
    from thokdesk.domain.world import World


@dataclass(frozen=True)
class Storefront:
    """A demo seller: a name and the catalogue categories it stocks."""

    key: str
    name: str
    blurb: str
    categories: tuple[str, ...]


STOREFRONTS: tuple[Storefront, ...] = (
    Storefront(
        "sharma",
        "Sharma Wholesale Mart",
        "biscuits, namkeen and chocolates",
        ("biscuits", "namkeen_chips", "chocolates"),
    ),
    Storefront(
        "gupta",
        "Gupta Kirana Traders",
        "atta, rice, dal, oil, salt, sugar and tea",
        ("atta_rice_dal", "edible_oil", "salt_sugar", "tea"),
    ),
    Storefront(
        "agarwal",
        "Agarwal Home Care",
        "soap, shampoo, detergent and toothpaste",
        ("bath_soap", "shampoo_sachets", "detergent", "toothpaste"),
    ),
    Storefront(
        "bansal",
        "Bansal Drinks and Noodles",
        "cold drinks, juices and noodles",
        ("cold_drinks_juices", "noodles"),
    ),
    Storefront("mittal", "Mittal Pooja Store", "agarbatti", ("agarbatti",)),
)


def storefront_by_key(key: str | None) -> Storefront | None:
    """The storefront with this key, or ``None``."""
    return next((f for f in STOREFRONTS if f.key == key), None)


def storefront_param(key: str | None) -> Storefront | None:
    """A ``storefront`` query value: ``None`` when absent, else the storefront; 422 when unknown."""
    if not key:
        return None
    front = storefront_by_key(key)
    if front is None:
        valid = ", ".join(f.key for f in STOREFRONTS)
        raise HTTPException(status_code=422, detail=f"Unknown storefront. Use: {valid}")
    return front


def sku_in_storefront(sku: Sku, front: Storefront) -> bool:
    """True when the SKU's category is one of the storefront's."""
    return sku.category in front.categories


def _line_sku_id(line: Any) -> str | None:
    if line.sku_id:
        return str(line.sku_id)
    match = line.match
    return str(match.sku_id) if match is not None and match.sku_id else None


def storefronts_of(order: Order, world: World, recorded: str | None = None) -> set[str]:
    """Keys of the storefronts ``order`` belongs to: the recorded one alone when it is a known
    storefront, else every storefront with a line whose SKU is in its categories."""
    if recorded and storefront_by_key(recorded) is not None:
        return {recorded}
    skus = world.catalogue.by_id()
    categories = {
        skus[sku_id].category
        for line in order.lines
        if (sku_id := _line_sku_id(line)) is not None and sku_id in skus
    }
    return {f.key for f in STOREFRONTS if categories.intersection(f.categories)}


def order_value_in(order: Order, world: World, front: Storefront) -> int:
    """Paise of the order's lines whose SKU is in the storefront (the order's value for it)."""
    skus = world.catalogue.by_id()
    total = 0
    for line in order.lines:
        sku_id = _line_sku_id(line)
        sku = skus.get(sku_id) if sku_id else None
        if sku is not None and sku_in_storefront(sku, front):
            total += line.quote.line_total_paise if line.quote is not None else 0
    return total


def storefront_names(keys: Iterable[str]) -> list[str]:
    """Storefront names for ``keys``, in ``STOREFRONTS`` order."""
    wanted = set(keys)
    return [f.name for f in STOREFRONTS if f.key in wanted]


def filter_orders_by_storefront(
    orders: list[Order], key: str | None, world: World, store: Any
) -> list[Order]:
    """The orders that belong to the storefront ``key`` (all of them when ``key`` is empty)."""
    if not key:
        return list(orders)
    recorded = store.order_storefronts([o.order_id for o in orders])
    return [o for o in orders if key in storefronts_of(o, world, recorded.get(o.order_id))]


__all__ = [
    "STOREFRONTS",
    "Storefront",
    "filter_orders_by_storefront",
    "order_value_in",
    "sku_in_storefront",
    "storefront_by_key",
    "storefront_names",
    "storefront_param",
    "storefronts_of",
]
