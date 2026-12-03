"""Saving and loading orders: upserts, version history and stale-version protection."""

from __future__ import annotations

from datetime import timedelta

import pytest

from tests.orders.factories import T0, make_order, stock_line
from thokdesk.domain import OrderStatus, ReasonCode
from thokdesk.orders import StaleOrderVersion, Store, transition

S = OrderStatus


def test_save_and_get_round_trip(store: Store) -> None:
    order = make_order("O-1", stock_line(1, "PARLE", 288))
    store.save_order(order)
    assert store.get_order("O-1") == order
    assert store.get_order("missing") is None


def test_newer_version_replaces_and_history_is_append_only(store: Store) -> None:
    v1 = make_order("O-1")
    v2 = transition(v1, S.AWAITING_CUSTOMER_CONFIRMATION, at=T0)
    v3 = transition(v2, S.AWAITING_OWNER_APPROVAL, reason=ReasonCode.CUSTOMER_CONFIRMED, at=T0)
    for version in (v1, v2, v3):
        store.save_order(version)
    assert store.get_order("O-1") == v3
    assert [o.version for o in store.order_history("O-1")] == [1, 2, 3]
    assert [o.status for o in store.order_history("O-1")] == [
        S.RECEIVED,
        S.AWAITING_CUSTOMER_CONFIRMATION,
        S.AWAITING_OWNER_APPROVAL,
    ]


def test_saving_the_same_version_again_is_a_no_op(store: Store) -> None:
    order = make_order("O-1")
    store.save_order(order)
    store.save_order(order)  # a retried handler
    assert len(store.order_history("O-1")) == 1


def test_changed_content_without_a_version_bump_is_refused(store: Store) -> None:
    order = make_order("O-1")
    store.save_order(order)
    sneaky = order.model_copy(update={"subtotal_paise": 999})
    with pytest.raises(StaleOrderVersion) as raised:
        store.save_order(sneaky)
    assert (raised.value.version, raised.value.stored_version) == (1, 1)
    assert store.get_order("O-1") == order


def test_older_version_is_refused_after_a_bump(store: Store) -> None:
    v1 = make_order("O-1")
    v2 = transition(v1, S.NEEDS_CLARIFICATION, at=T0)
    store.save_order(v2)
    with pytest.raises(StaleOrderVersion):
        store.save_order(v1)  # e.g. a stale button tap re-saving the old draft
    assert store.get_order("O-1") == v2


def test_two_writers_from_the_same_version_only_one_wins(store: Store) -> None:
    v1 = make_order("O-1", status=S.AWAITING_OWNER_APPROVAL)
    store.save_order(v1)
    approved = transition(v1, S.APPROVED, reason=ReasonCode.OWNER_APPROVED, at=T0)
    rejected = transition(v1, S.REJECTED, reason=ReasonCode.OWNER_REJECTED, at=T0)
    store.save_order(approved)
    with pytest.raises(StaleOrderVersion):
        store.save_order(rejected)
    stored = store.get_order("O-1")
    assert stored is not None and stored.status is S.APPROVED


def test_open_orders_exclude_terminal_ones(store: Store) -> None:
    store.save_order(make_order("O-1"))
    store.save_order(transition(make_order("O-2"), S.CANCELLED, at=T0))
    store.save_order(make_order("O-3", status=S.APPROVED))
    store.save_order(make_order("O-4", customer_id="C999"))
    assert [o.order_id for o in store.open_orders_for("C001")] == ["O-1", "O-3"]


def test_list_orders_by_status_and_recency(store: Store) -> None:
    base = make_order("O-1")
    store.save_order(base)
    store.save_order(make_order("O-2", status=S.HELD))
    later = transition(make_order("O-3"), S.NEEDS_CLARIFICATION, at=T0 + timedelta(hours=1))
    store.save_order(later)
    assert [o.order_id for o in store.list_orders()] == ["O-3", "O-1", "O-2"]
    assert [o.order_id for o in store.list_orders(S.HELD)] == ["O-2"]
    assert len(store.list_orders(limit=1)) == 1
