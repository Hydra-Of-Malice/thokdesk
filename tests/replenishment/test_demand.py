"""Building demand history from approved orders and from shop purchase summaries."""

from __future__ import annotations

from datetime import timedelta

from tests.replenishment.factories import TODAY, make_order, make_sku
from thokdesk.domain import Catalogue, CustomerHistory, PurchaseHistoryItem
from thokdesk.domain.enums import LineStatus, OrderStatus
from thokdesk.replenishment import DemandSource, demand_from_orders

CATALOGUE = Catalogue(
    skus=[make_sku("A", "Item A", "general", 12), make_sku("B", "Item B", "general", 12)]
)
APPROVED = OrderStatus.APPROVED


def test_requested_pieces_count_not_filled_pieces() -> None:
    orders = [
        make_order("O1", [("A", 30, 10, LineStatus.PART_FILLED)], status=APPROVED, created=TODAY),
        make_order(
            "O2", [("A", 5, 5, LineStatus.OK)], status=APPROVED, created=TODAY - timedelta(days=2)
        ),
    ]
    demand = demand_from_orders(orders, CATALOGUE)
    history = demand["A"]
    assert history.end_on == TODAY
    assert history.pieces == (5, 0, 30)  # starts at the first approved order
    assert history.source is DemandSource.ORDERS


def test_only_approved_known_and_live_lines_count() -> None:
    orders = [
        make_order("O1", [("A", 7, 7, LineStatus.OK)], status=APPROVED),
        make_order("O2", [("A", 99, 0, LineStatus.OK)]),  # not approved
        make_order("O3", [("A", 50, 0, LineStatus.REMOVED)], status=APPROVED),
        make_order("O4", [("ZZZ", 50, 50, LineStatus.OK)], status=APPROVED),  # unknown SKU
    ]
    demand = demand_from_orders(orders, CATALOGUE)
    assert list(demand) == ["A"]
    assert demand["A"].pieces == (7,)


def test_window_limits_the_series() -> None:
    old = TODAY - timedelta(days=100)
    orders = [
        make_order("O1", [("A", 4, 4, LineStatus.OK)], status=APPROVED, created=old),
        make_order("O2", [("A", 6, 6, LineStatus.OK)], status=APPROVED, created=TODAY),
    ]
    demand = demand_from_orders(orders, CATALOGUE, window_days=56)
    assert len(demand["A"].pieces) == 56
    assert sum(demand["A"].pieces) == 6


def test_customer_history_fills_skus_without_orders() -> None:
    history = CustomerHistory(
        customer_id="C-001",
        items={
            "B": PurchaseHistoryItem(
                sku_id="B",
                times_ordered=4,
                median_qty_pieces=12,
                max_qty_pieces=24,
                last_ordered_on=TODAY,
            ),
            "A": PurchaseHistoryItem(
                sku_id="A",
                times_ordered=9,
                median_qty_pieces=99,
                max_qty_pieces=99,
                last_ordered_on=TODAY,
            ),
        },
    )
    orders = [make_order("O1", [("A", 7, 7, LineStatus.OK)], status=APPROVED, created=TODAY)]
    demand = demand_from_orders(orders, CATALOGUE, histories=[history], end_on=TODAY)
    assert demand["A"].source is DemandSource.ORDERS  # dated orders win over summaries
    assert demand["A"].pieces == (7,)
    # B is estimated, but the series only starts at the first approved order (today)
    assert demand["B"].source is DemandSource.CUSTOMER_HISTORY
    assert demand["B"].pieces == (12,)


def test_customer_history_alone_spreads_purchases_over_the_window() -> None:
    history = CustomerHistory(
        customer_id="C-001",
        items={
            "B": PurchaseHistoryItem(
                sku_id="B",
                times_ordered=4,
                median_qty_pieces=12,
                max_qty_pieces=24,
                last_ordered_on=TODAY,
            )
        },
    )
    demand = demand_from_orders([], CATALOGUE, histories=[history])
    series = demand["B"].pieces
    assert len(series) == 56
    assert sum(series) == 48  # 4 purchases x 12, every 14 days back from today
    assert [i for i, v in enumerate(series) if v] == [13, 27, 41, 55]


def test_no_data_gives_no_history() -> None:
    assert demand_from_orders([], CATALOGUE) == {}


def test_fulfilled_orders_stay_in_demand_history() -> None:
    """Dispatch and delivery preserve the demand from an approved sale."""
    orders = [
        make_order("O1", [("A", 7, 7, LineStatus.OK)], status=OrderStatus.DISPATCHED),
        make_order("O2", [("A", 5, 5, LineStatus.OK)], status=OrderStatus.DELIVERED),
    ]
    assert demand_from_orders(orders, CATALOGUE)["A"].pieces == (12,)
