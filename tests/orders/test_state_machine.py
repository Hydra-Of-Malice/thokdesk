"""The order state machine: every allowed and every forbidden transition."""

from __future__ import annotations

import itertools
from datetime import UTC, datetime

import pytest

from tests.orders.factories import T0, make_order
from thokdesk.domain import OrderAction, OrderStatus, ReasonCode
from thokdesk.orders import (
    TERMINAL_STATUSES,
    InvalidTransition,
    can_transition,
    status_for_action,
    transition,
)

S = OrderStatus

ALLOWED = {
    (S.RECEIVED, S.NEEDS_CLARIFICATION),
    (S.RECEIVED, S.AWAITING_CUSTOMER_CONFIRMATION),
    (S.RECEIVED, S.HELD),
    (S.RECEIVED, S.REJECTED),
    (S.RECEIVED, S.CANCELLED),
    (S.NEEDS_CLARIFICATION, S.NEEDS_CLARIFICATION),
    (S.NEEDS_CLARIFICATION, S.AWAITING_CUSTOMER_CONFIRMATION),
    (S.NEEDS_CLARIFICATION, S.HELD),
    (S.NEEDS_CLARIFICATION, S.REJECTED),
    (S.NEEDS_CLARIFICATION, S.CANCELLED),
    (S.NEEDS_CLARIFICATION, S.EXPIRED),
    (S.AWAITING_CUSTOMER_CONFIRMATION, S.AWAITING_CUSTOMER_CONFIRMATION),
    (S.AWAITING_CUSTOMER_CONFIRMATION, S.AWAITING_OWNER_APPROVAL),
    (S.AWAITING_CUSTOMER_CONFIRMATION, S.NEEDS_CLARIFICATION),
    (S.AWAITING_CUSTOMER_CONFIRMATION, S.HELD),
    (S.AWAITING_CUSTOMER_CONFIRMATION, S.REJECTED),
    (S.AWAITING_CUSTOMER_CONFIRMATION, S.CANCELLED),
    (S.AWAITING_CUSTOMER_CONFIRMATION, S.EXPIRED),
    (S.AWAITING_OWNER_APPROVAL, S.APPROVED),
    (S.AWAITING_OWNER_APPROVAL, S.REJECTED),
    (S.AWAITING_OWNER_APPROVAL, S.AWAITING_CUSTOMER_CONFIRMATION),
    (S.AWAITING_OWNER_APPROVAL, S.HELD),  # credit recheck at approval
    (S.AWAITING_OWNER_APPROVAL, S.CANCELLED),
    (S.AWAITING_OWNER_APPROVAL, S.EXPIRED),
    (S.HELD, S.AWAITING_OWNER_APPROVAL),
    (S.HELD, S.CANCELLED),
    (S.APPROVED, S.CANCELLED),
    (S.APPROVED, S.DISPATCHED),
    (S.DISPATCHED, S.DELIVERED),
}
ALL_PAIRS = list(itertools.product(OrderStatus, repeat=2))
FORBIDDEN = [pair for pair in ALL_PAIRS if pair not in ALLOWED]


def _reason_for(dst: OrderStatus) -> ReasonCode | None:
    return ReasonCode.OWNER_APPROVED if dst is S.APPROVED else None


@pytest.mark.parametrize(("src", "dst"), sorted(ALLOWED))
def test_allowed_transitions(src: OrderStatus, dst: OrderStatus) -> None:
    assert can_transition(src, dst)
    order = make_order(status=src)
    moved = transition(order, dst, reason=_reason_for(dst))
    assert moved.status is dst
    assert moved.version == order.version + 1


@pytest.mark.parametrize(("src", "dst"), FORBIDDEN)
def test_forbidden_transitions(src: OrderStatus, dst: OrderStatus) -> None:
    assert not can_transition(src, dst)
    with pytest.raises(InvalidTransition) as raised:
        transition(make_order(status=src), dst, reason=_reason_for(dst))
    assert (raised.value.src, raised.value.dst) == (src, dst)


def test_every_pair_is_classified() -> None:
    assert len(ALLOWED) + len(FORBIDDEN) == len(OrderStatus) ** 2


def test_owner_approval_is_the_only_way_to_approved() -> None:
    sources = {src for src, dst in ALLOWED if dst is S.APPROVED}
    assert sources == {S.AWAITING_OWNER_APPROVAL}


def test_approval_without_the_owner_reason_is_refused() -> None:
    pending = make_order(status=S.AWAITING_OWNER_APPROVAL)
    for reason in (None, ReasonCode.CUSTOMER_CONFIRMED):
        with pytest.raises(InvalidTransition, match="owner_approved"):
            transition(pending, S.APPROVED, reason=reason)


def test_held_order_can_only_be_overridden_or_cancelled() -> None:
    targets = {dst for src, dst in ALLOWED if src is S.HELD}
    assert targets == {S.AWAITING_OWNER_APPROVAL, S.CANCELLED}


def test_terminal_statuses_have_no_way_out() -> None:
    assert {S.REJECTED, S.CANCELLED, S.EXPIRED, S.DELIVERED} == TERMINAL_STATUSES


def test_transition_bumps_version_and_time_and_records_the_reason() -> None:
    order = make_order(status=S.AWAITING_CUSTOMER_CONFIRMATION)
    later = datetime(2026, 12, 3, 11, 0, tzinfo=UTC)
    moved = transition(
        order, S.AWAITING_OWNER_APPROVAL, reason=ReasonCode.CUSTOMER_CONFIRMED, at=later
    )
    assert (moved.version, moved.updated_at, moved.created_at) == (2, later, T0)
    assert moved.reason_codes == [ReasonCode.CUSTOMER_CONFIRMED]
    # the input is untouched: the old version stays valid only for the old object
    assert (order.version, order.status) == (1, S.AWAITING_CUSTOMER_CONFIRMATION)


def test_default_time_is_now_in_utc() -> None:
    before = datetime.now(UTC)
    moved = transition(make_order(), S.NEEDS_CLARIFICATION)
    assert before <= moved.updated_at <= datetime.now(UTC)
    assert moved.updated_at.utcoffset() is not None


def test_full_happy_path_bumps_version_at_every_step() -> None:
    order = make_order()
    order = transition(order, S.AWAITING_CUSTOMER_CONFIRMATION)
    order = transition(order, S.AWAITING_OWNER_APPROVAL, reason=ReasonCode.CUSTOMER_CONFIRMED)
    order = transition(order, S.APPROVED, reason=ReasonCode.OWNER_APPROVED)
    assert order.version == 4
    assert order.reason_codes == [ReasonCode.CUSTOMER_CONFIRMED, ReasonCode.OWNER_APPROVED]


@pytest.mark.parametrize(
    ("action", "status"),
    [
        (OrderAction.ACCEPT, S.AWAITING_CUSTOMER_CONFIRMATION),
        (OrderAction.PART_FILL, S.AWAITING_CUSTOMER_CONFIRMATION),
        (OrderAction.ASK, S.NEEDS_CLARIFICATION),
        (OrderAction.HOLD, S.HELD),
        (OrderAction.REJECT, S.REJECTED),
    ],
)
def test_status_for_action_never_skips_the_read_back(
    action: OrderAction, status: OrderStatus
) -> None:
    assert status_for_action(action) is status
    assert can_transition(S.RECEIVED, status)
