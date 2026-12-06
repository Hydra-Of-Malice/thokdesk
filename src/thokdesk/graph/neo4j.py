"""Neo4j storage for the purchase graph, using the optional official driver."""

from __future__ import annotations

from dataclasses import asdict
from itertools import batched
from threading import Lock
from typing import TYPE_CHECKING

from thokdesk.graph.base import Product, Purchase, Shop, Snapshot

if TYPE_CHECKING:
    from collections.abc import Sequence

    from neo4j import ManagedTransaction

_BATCH_SIZE = 500
_CONSTRAINTS = (
    ("Shop", "customer_id"),
    ("Sku", "sku_id"),
    ("Area", "name"),
    ("Brand", "name"),
    ("Category", "name"),
)
_WRITE_SHOPS = """
UNWIND $rows AS row
MERGE (s:Shop:ThokDeskPurchase {graph_id: $graph_id, customer_id: row.customer_id})
SET s.name = row.name, s.area = row.area, s.tier = row.tier
MERGE (a:Area:ThokDeskPurchase {graph_id: $graph_id, name: row.area})
MERGE (s)-[:IN]->(a)
"""
_WRITE_PRODUCTS = """
UNWIND $rows AS row
MERGE (p:Sku:ThokDeskPurchase {graph_id: $graph_id, sku_id: row.sku_id})
SET p.name = row.name, p.brand = row.brand, p.category = row.category
MERGE (b:Brand:ThokDeskPurchase {graph_id: $graph_id, name: row.brand})
MERGE (c:Category:ThokDeskPurchase {graph_id: $graph_id, name: row.category})
MERGE (p)-[:OF_BRAND]->(b)
MERGE (p)-[:IN_CATEGORY]->(c)
"""
_WRITE_PURCHASES = """
UNWIND $rows AS row
MATCH (s:Shop:ThokDeskPurchase {graph_id: $graph_id, customer_id: row.customer_id}),
      (p:Sku:ThokDeskPurchase {graph_id: $graph_id, sku_id: row.sku_id})
MERGE (s)-[b:BOUGHT]->(p)
SET b.times = row.times, b.pieces = row.pieces, b.value_paise = row.value_paise,
    b.last_on = row.last_on
"""


class Neo4jGraph:
    """Persist each graph in its own scope inside a Neo4j database."""

    def __init__(
        self,
        uri: str,
        *,
        user: str = "",
        password: str = "",
        database: str = "",
        graph_id: str = "default",
    ) -> None:
        try:
            from neo4j import GraphDatabase
        except ImportError as exc:
            raise RuntimeError("Install Neo4j support with uv sync --extra graph") from exc

        self._driver = GraphDatabase.driver(
            uri,
            auth=(user, password) if user or password else None,
            connection_timeout=3,
            connection_acquisition_timeout=5,
            max_transaction_retry_time=0,
        )
        self._database = database or None
        self._bookmarks = GraphDatabase.bookmark_manager()
        self._graph_id = graph_id
        self._constraints_ready = False
        self._lock = Lock()

    def replace(self, snapshot: Snapshot) -> None:
        """Rebuild this graph in one transaction and ensure its uniqueness constraints."""
        with self._lock, self._session() as session:
            if not self._constraints_ready:
                for label, key in _CONSTRAINTS:
                    session.run(
                        f"CREATE CONSTRAINT thokdesk_purchase_{label.lower()} IF NOT EXISTS "
                        f"FOR (n:{label}) REQUIRE (n.graph_id, n.{key}) IS UNIQUE"
                    ).consume()
                self._constraints_ready = True
            session.execute_write(self._replace, snapshot)

    def replace_purchases(self, customer_id: str, purchases: tuple[Purchase, ...]) -> None:
        """Replace one shop's purchase edges in a single write transaction."""
        with self._lock, self._session() as session:
            session.execute_write(self._replace_purchases, customer_id, purchases)

    def snapshot(self) -> Snapshot:
        """Read the reference nodes and purchase relationships from Neo4j."""
        with self._lock, self._session() as session:
            return session.execute_read(self._snapshot)

    def close(self) -> None:
        """Close the driver's connection pool."""
        with self._lock:
            self._driver.close()

    def _session(self):
        return self._driver.session(database=self._database, bookmark_manager=self._bookmarks)

    def _replace(self, tx: ManagedTransaction, snapshot: Snapshot) -> None:
        tx.run(
            "MATCH (n:ThokDeskPurchase {graph_id: $graph_id}) DETACH DELETE n",
            graph_id=self._graph_id,
        ).consume()
        self._write(tx, _WRITE_SHOPS, snapshot.shops)
        self._write(tx, _WRITE_PRODUCTS, snapshot.products)
        self._write(tx, _WRITE_PURCHASES, snapshot.purchases)

    def _replace_purchases(
        self, tx: ManagedTransaction, customer_id: str, purchases: tuple[Purchase, ...]
    ) -> None:
        tx.run(
            "MATCH (:Shop:ThokDeskPurchase {graph_id: $graph_id, customer_id: $customer_id})"
            "-[b:BOUGHT]->(:Sku:ThokDeskPurchase {graph_id: $graph_id}) DELETE b",
            graph_id=self._graph_id,
            customer_id=customer_id,
        ).consume()
        self._write(tx, _WRITE_PURCHASES, purchases)

    def _write(
        self, tx: ManagedTransaction, query: str, rows: Sequence[Shop | Product | Purchase]
    ) -> None:
        for batch in batched(rows, _BATCH_SIZE):
            tx.run(query, graph_id=self._graph_id, rows=[asdict(row) for row in batch]).consume()

    def _snapshot(self, tx: ManagedTransaction) -> Snapshot:
        shops = tx.run(
            """
            MATCH (s:Shop:ThokDeskPurchase {graph_id: $graph_id})-[:IN]->(a:Area)
            RETURN s.customer_id AS customer_id, s.name AS name, a.name AS area, s.tier AS tier
            """,
            graph_id=self._graph_id,
        )
        shop_rows = tuple(Shop(**row.data()) for row in shops)
        products = tx.run(
            """
            MATCH (p:Sku:ThokDeskPurchase {graph_id: $graph_id})-[:OF_BRAND]->(b:Brand),
                  (p)-[:IN_CATEGORY]->(c:Category)
            RETURN p.sku_id AS sku_id, p.name AS name, b.name AS brand, c.name AS category
            """,
            graph_id=self._graph_id,
        )
        product_rows = tuple(Product(**row.data()) for row in products)
        purchases = tx.run(
            """
            MATCH (s:Shop:ThokDeskPurchase {graph_id: $graph_id})-[b:BOUGHT]->(p:Sku)
            RETURN s.customer_id AS customer_id, p.sku_id AS sku_id, b.times AS times,
                   b.pieces AS pieces, b.value_paise AS value_paise, b.last_on AS last_on
            """,
            graph_id=self._graph_id,
        )
        purchase_rows = tuple(
            Purchase(
                row["customer_id"],
                row["sku_id"],
                row["times"],
                row["pieces"],
                row["value_paise"],
                row["last_on"].to_native(),
            )
            for row in purchases
        )
        return Snapshot(shop_rows, product_rows, purchase_rows)
