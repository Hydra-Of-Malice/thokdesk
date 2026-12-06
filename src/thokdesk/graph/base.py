"""Value types and storage contract for the purchase graph."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Protocol


@dataclass(frozen=True)
class Shop:
    """A customer in the graph, identified by its customer ID."""

    customer_id: str
    name: str
    area: str
    tier: str


@dataclass(frozen=True)
class Product:
    """A catalogue SKU and the brand and category it belongs to."""

    sku_id: str
    name: str
    brand: str
    category: str


@dataclass(frozen=True)
class Purchase:
    """The BOUGHT relationship for one shop and SKU."""

    customer_id: str
    sku_id: str
    times: int
    pieces: int
    value_paise: int
    last_on: date


@dataclass(frozen=True)
class Snapshot:
    """A point-in-time view of the shops, products and purchases in the graph."""

    shops: tuple[Shop, ...] = ()
    products: tuple[Product, ...] = ()
    purchases: tuple[Purchase, ...] = ()


class PurchaseGraph(Protocol):
    """Persistence for a derived graph of purchases, with atomic replacement operations."""

    def replace(self, snapshot: Snapshot) -> None:
        """Replace the graph with a full snapshot."""
        ...

    def replace_purchases(self, customer_id: str, purchases: tuple[Purchase, ...]) -> None:
        """Replace the BOUGHT relationships for an existing shop."""
        ...

    def snapshot(self) -> Snapshot:
        """Read a consistent view of the graph."""
        ...

    def close(self) -> None:
        """Release any resources held by the backend."""
        ...
