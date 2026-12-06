# Purchase graph

The owner insights API reads a graph of shops, their catalogue purchases, and the areas, brands
and categories they belong to. See the [API routes](../app/README.md#routes) and
[Neo4j setup](../../../docs/setup.md#optional-neo4j-purchase-graph).

| Node | Identity | Properties |
|---|---|---|
| Shop | `customer_id` | `name`, `area`, `tier` |
| Sku | `sku_id` | `name`, `brand`, `category` |
| Area, Brand, Category | `name` | |

- `(Shop)-[:BOUGHT]->(Sku)` holds `times`, `pieces`, `value_paise` and `last_on`.
- `(Shop)-[:IN]->(Area)`, `(Sku)-[:OF_BRAND]->(Brand)` and
  `(Sku)-[:IN_CATEGORY]->(Category)` connect the reference data.

The runtime initializes a `PurchaseGraph` on the first insights request or approval.
`MemoryGraph` represents purchase edges as Python adjacency data and dimension links by name.
`Neo4jGraph` persists the nodes and edges, creates uniqueness constraints on first sync, and
writes parameterized `MERGE` statements in `UNWIND` batches. Neo4j scopes the imported data by
`graph_id` under the `ThokDeskPurchase` label. The application uses the `default` scope.
Both backends run the same insight calculations on a graph snapshot.

## Sync

`resync(graph, world, store)` replaces the derived graph from the current seed world and SQL
orders with status `APPROVED`. Seed histories record purchase counts, medians and latest dates.
Seed pieces are estimated as count × median pieces. Seed value uses the shop's list price per
piece, falling back to the SKU's MRP when that rate is absent.

Approved orders contribute filled pieces and stored line totals. Multiple filled lines for a SKU
count as one purchase per order. The approval's stored update date contributes to the latest
purchase date.

After saving an approval, `upsert_approved_order` refreshes that shop's purchase edges from SQL
and seed history. Repeating an update keeps the same totals. The runtime serializes approval
updates with full rebuilds. If a graph write fails, approval and confirmation continue and the
failure is logged. The owner can rebuild the graph with `POST /api/v1/insights/resync`, including
after correcting reference data or removing approved orders from the source.

## Metrics

| Insight | Calculation |
|---|---|
| Bought together | Lift is (shops buying both × shops with any purchase) ÷ (shops buying the requested SKU × shops buying the other SKU). Rank by descending lift, then shared shop count and SKU ID. |
| Recommendations | Other shops in the same area and tier contribute SKUs the target shop has never bought. Rank by descending peer buyer count, then SKU ID. |
| Dormant shops | Include previous buyers whose latest purchase is at least the requested number of days before the seed world's business date. Show the oldest activity first and usual products by purchase frequency. |
| Share by area | Sum pieces and sales value for each brand or category. Share is the group's value divided by total purchase value in that area, expressed as a fraction. |

## Tests

`uv run pytest -q tests/graph` runs the offline cases. For a Neo4j integration check, set
`NEO4J_URI` and any connection credentials as environment variables, then run
`uv run --extra graph pytest -q -m live tests/graph`. The live case writes and removes a
temporary graph scope.
