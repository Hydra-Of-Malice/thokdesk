"""In-process purchase graph for offline use."""

from __future__ import annotations

from collections import defaultdict
from threading import Lock

from thokdesk.graph.base import Product, Purchase, Shop, Snapshot


class MemoryGraph:
    """A Python graph with purchase edges indexed by shop."""

    def __init__(self) -> None:
        self._shops: tuple[Shop, ...] = ()
        self._products: tuple[Product, ...] = ()
        self._purchases: dict[str, tuple[Purchase, ...]] = {}
        self._lock = Lock()

    def replace(self, snapshot: Snapshot) -> None:
        """Replace all nodes and edges atomically."""
        grouped: dict[str, list[Purchase]] = defaultdict(list)
        for purchase in snapshot.purchases:
            grouped[purchase.customer_id].append(purchase)
        with self._lock:
            self._shops = snapshot.shops
            self._products = snapshot.products
            self._purchases = {key: tuple(rows) for key, rows in grouped.items()}

    def replace_purchases(self, customer_id: str, purchases: tuple[Purchase, ...]) -> None:
        """Replace the purchase edges of one shop."""
        with self._lock:
            self._purchases[customer_id] = purchases

    def snapshot(self) -> Snapshot:
        """Return a view that remains stable across writes."""
        with self._lock:
            return Snapshot(
                self._shops,
                self._products,
                tuple(row for rows in self._purchases.values() for row in rows),
            )

    def close(self) -> None:
        """The in-memory backend has no external resources to close."""
