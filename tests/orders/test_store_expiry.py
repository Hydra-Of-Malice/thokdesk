"""``Store.expire_stale``: orders the shop never answered expire and give their stock back."""

from __future__ import annotations

import threading
from datetime import timedelta

import pytest

from tests.orders.factories import T0, Clock, make_order, stock_line
from thokdesk.domain import Order, OrderStatus, StockLevel
from thokdesk.orders import AWAITING_CUSTOMER, Store, transition

S = OrderStatus
TIMEOUT = timedelta(hours=12)


def _waiting(store: Store, order_id: str, status: S = S.AWAITING_CUSTOMER_CONFIRMATION) -> Order:
    """A saved order of 30 pieces of A in ``status``, last updated at T0."""
    order = make_order(order_id, stock_line(1, "A", 30), status=status)
    store.save_order(order)
    return order


def _reserved(store: Store) -> int:
    return store.stock_snapshot()["A"].reserved_pieces


@pytest.fixture
def seeded(store: Store) -> Store:
    store.seed_stock([StockLevel(sku_id="A", on_hand_pieces=100)])
    return store


def test_a_stale_read_back_expires_and_gives_its_stock_back(seeded: Store, clock: Clock) -> None:
    order = _waiting(seeded, "O-1")
    seeded.reserve_stock(order)
    assert _reserved(seeded) == 30

    clock.advance(hours=12)
    assert seeded.expire_stale(older_than=TIMEOUT) == ["O-1"]

    expired = seeded.get_order("O-1")
    assert expired is not None
    assert (expired.status, expired.version) == (S.EXPIRED, order.version + 1)
    assert expired.updated_at == clock.now
    assert _reserved(seeded) == 0
    assert [o.status for o in seeded.order_history("O-1")] == [order.status, S.EXPIRED]
    entry = seeded.audit_log("O-1")[-1]
    assert entry["event"] == "order_expired"
    assert entry["payload"] == {
        "status": "expired",
        "version": 2,
        "from_status": "awaiting_customer_confirmation",
        "idle_seconds": 12 * 3600,
        "older_than_seconds": 12 * 3600,
        "released": {"A": 30},
    }
    assert seeded.verify_audit_chain()
    assert seeded.open_orders_for("C001") == []


def test_orders_waiting_less_than_the_timeout_are_left_alone(seeded: Store, clock: Clock) -> None:
    _waiting(seeded, "O-1")
    clock.advance(hours=11, minutes=59)
    assert seeded.expire_stale(older_than=TIMEOUT) == []
    assert seeded.get_order("O-1").status is S.AWAITING_CUSTOMER_CONFIRMATION


def test_unanswered_questions_expire_but_owner_and_final_states_do_not(
    seeded: Store, clock: Clock
) -> None:
    _waiting(seeded, "O-ASK", S.NEEDS_CLARIFICATION)
    for status in (S.AWAITING_OWNER_APPROVAL, S.HELD, S.APPROVED, S.CANCELLED):
        _waiting(seeded, f"O-{status.value}", status)
    clock.advance(days=3)
    assert seeded.expire_stale(older_than=TIMEOUT) == ["O-ASK"]
    assert seeded.get_order("O-held").status is S.HELD
    assert seeded.get_order("O-awaiting_owner_approval").status is S.AWAITING_OWNER_APPROVAL


def test_statuses_can_be_narrowed_but_only_to_ones_that_can_expire(
    seeded: Store, clock: Clock
) -> None:
    _waiting(seeded, "O-ASK", S.NEEDS_CLARIFICATION)
    _waiting(seeded, "O-READ", S.AWAITING_CUSTOMER_CONFIRMATION)
    clock.advance(days=1)
    only = {S.AWAITING_CUSTOMER_CONFIRMATION}
    assert seeded.expire_stale(older_than=TIMEOUT, statuses=only) == ["O-READ"]
    with pytest.raises(ValueError, match="cannot expire"):
        seeded.expire_stale(older_than=TIMEOUT, statuses={S.HELD})
    with pytest.raises(ValueError, match="positive"):
        seeded.expire_stale(older_than=timedelta(0))
    assert frozenset({S.NEEDS_CLARIFICATION, S.AWAITING_CUSTOMER_CONFIRMATION}) == (
        AWAITING_CUSTOMER
    )


def test_longest_waiting_first_and_an_explicit_now(seeded: Store) -> None:
    for order_id, minutes in (("O-B", 30), ("O-A", 0), ("O-C", 60)):
        order = make_order(order_id, stock_line(1, "A", 1), status=S.NEEDS_CLARIFICATION)
        stamped = order.model_copy(update={"updated_at": T0 + timedelta(minutes=minutes)})
        seeded.save_order(stamped)
    later = T0 + timedelta(hours=13)
    assert seeded.expire_stale(now=later, older_than=TIMEOUT) == ["O-A", "O-B", "O-C"]


def test_a_second_sweep_finds_nothing(seeded: Store, clock: Clock) -> None:
    _waiting(seeded, "O-1")
    clock.advance(days=1)
    assert seeded.expire_stale(older_than=TIMEOUT) == ["O-1"]
    assert seeded.expire_stale(older_than=TIMEOUT) == []
    assert [e["event"] for e in seeded.audit_log("O-1")] == ["order_expired"]


def test_an_order_that_changed_after_it_was_listed_is_left_alone(
    seeded: Store, clock: Clock
) -> None:
    listed = _waiting(seeded, "O-1")
    clock.advance(days=1)
    confirmed = transition(listed, S.AWAITING_OWNER_APPROVAL, at=clock.now)
    seeded.save_order(confirmed)  # the shop tapped "Haan" while the sweep was running
    assert seeded._expire(listed, clock.now, TIMEOUT) is False
    assert seeded.get_order("O-1").status is S.AWAITING_OWNER_APPROVAL
    assert seeded.audit_log("O-1") == []


def test_concurrent_sweeps_expire_each_order_once(file_store: Store) -> None:
    file_store.seed_stock([StockLevel(sku_id="A", on_hand_pieces=1000)])
    for i in range(8):
        order = make_order(
            f"O-{i}", stock_line(1, "A", 10), status=S.AWAITING_CUSTOMER_CONFIRMATION
        )
        file_store.save_order(order)
        file_store.reserve_stock(order)
    later = T0 + timedelta(days=1)
    results: list[list[str]] = []
    lock = threading.Lock()

    def sweep() -> None:
        expired = file_store.expire_stale(now=later, older_than=TIMEOUT)
        with lock:
            results.append(expired)

    threads = [threading.Thread(target=sweep) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    everything = [order_id for run in results for order_id in run]
    assert sorted(everything) == [f"O-{i}" for i in range(8)]  # each exactly once
    assert file_store.stock_snapshot()["A"].reserved_pieces == 0
    assert len([e for e in file_store.audit_log() if e["event"] == "order_expired"]) == 8
    assert file_store.verify_audit_chain()
