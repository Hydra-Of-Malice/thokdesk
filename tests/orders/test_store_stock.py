"""Stock reservations: atomic, partial when short, idempotent, and safe under concurrency.

The concurrency tests use real threads against a file-backed SQLite database in WAL mode, so the
conditional ``UPDATE ... WHERE on_hand - reserved >= :qty`` is exercised by competing writers.
"""

from __future__ import annotations

import threading

from tests.orders.factories import make_order, stock_line
from thokdesk.domain import LineStatus, Order, StockLevel
from thokdesk.orders import Store


def _seed(store: Store, **levels: int) -> None:
    store.seed_stock([StockLevel(sku_id=sku, on_hand_pieces=n) for sku, n in levels.items()])


def _reserved(store: Store, sku: str) -> int:
    return store.stock_snapshot()[sku].reserved_pieces


def test_seed_and_snapshot(store: Store) -> None:
    store.seed_stock([StockLevel(sku_id="A", on_hand_pieces=10, reserved_pieces=2)])
    store.seed_stock([StockLevel(sku_id="B", on_hand_pieces=5)])
    store.seed_stock([StockLevel(sku_id="A", on_hand_pieces=12, reserved_pieces=2)])  # overwrite
    snap = store.stock_snapshot()
    assert (snap["A"].on_hand_pieces, snap["A"].available_pieces) == (12, 10)
    assert snap["B"].reserved_pieces == 0


def test_full_reservation(store: Store) -> None:
    _seed(store, A=100, B=50)
    order = make_order("O-1", stock_line(1, "A", 30), stock_line(2, "B", 50))
    assert store.reserve_stock(order) == {"A": 30, "B": 50}
    assert (_reserved(store, "A"), _reserved(store, "B")) == (30, 50)


def test_partial_reservation_takes_what_is_left(store: Store) -> None:
    _seed(store, A=10)
    assert store.reserve_stock(make_order("O-1", stock_line(1, "A", 8))) == {"A": 8}
    assert store.reserve_stock(make_order("O-2", stock_line(1, "A", 8))) == {"A": 2}
    assert store.reserve_stock(make_order("O-3", stock_line(1, "A", 8))) == {"A": 0}
    assert _reserved(store, "A") == 10


def test_unknown_sku_reserves_nothing(store: Store) -> None:
    assert store.reserve_stock(make_order("O-1", stock_line(1, "GHOST", 5))) == {"GHOST": 0}


def test_only_decided_lines_are_reserved_and_fills_win_over_requests(store: Store) -> None:
    _seed(store, A=100, B=100, C=100)
    order = make_order(
        "O-1",
        stock_line(1, "A", 30, filled=24, status=LineStatus.PART_FILLED),
        stock_line(2, "B", 10, status=LineStatus.NEEDS_CLARIFICATION),
        stock_line(3, "C", 10, filled=0, status=LineStatus.OUT_OF_STOCK),
        stock_line(4, "A", 6),  # same SKU again: summed
    )
    assert store.reserve_stock(order) == {"A": 30}


def test_reserve_is_idempotent_per_order(store: Store) -> None:
    _seed(store, A=10)
    order = make_order("O-1", stock_line(1, "A", 4))
    assert store.reserve_stock(order) == {"A": 4}
    assert store.reserve_stock(order) == {"A": 4}  # a retried approval handler
    assert _reserved(store, "A") == 4


def test_release_returns_stock_and_is_idempotent(store: Store) -> None:
    _seed(store, A=10)
    order = make_order("O-1", stock_line(1, "A", 4))
    store.reserve_stock(order)
    store.release_stock(order)
    store.release_stock(order)
    assert _reserved(store, "A") == 0
    assert store.reserve_stock(order) == {"A": 4}  # can reserve again after a release


def test_two_orders_race_for_the_last_three_cases(file_store: Store) -> None:
    _seed(file_store, OIL=3)
    orders = [make_order(f"O-{i}", stock_line(1, "OIL", 3)) for i in (1, 2)]
    results = _race(file_store, orders)
    assert sorted(r["OIL"] for r in results) == [0, 3]
    assert _reserved(file_store, "OIL") == 3


def test_many_orders_never_oversell(file_store: Store) -> None:
    _seed(file_store, A=25)
    orders = [make_order(f"O-{i}", stock_line(1, "A", 3)) for i in range(16)]
    results = _race(file_store, orders)
    granted = sorted(r["A"] for r in results)
    assert sum(granted) == 25
    assert granted.count(3) == 8 and granted.count(1) == 1  # 8 full fills + 1 part-fill of 1
    assert _reserved(file_store, "A") == 25


def _race(store: Store, orders: list[Order]) -> list[dict[str, int]]:
    barrier = threading.Barrier(len(orders))
    results: list[dict[str, int]] = []
    lock = threading.Lock()

    def reserve(order: Order) -> None:
        barrier.wait()
        got = store.reserve_stock(order)
        with lock:
            results.append(got)

    threads = [threading.Thread(target=reserve, args=(o,)) for o in orders]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(results) == len(orders)
    return results
