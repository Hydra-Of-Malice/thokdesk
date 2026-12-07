"""The order lifecycle as an explicit transition table.

Two human gates guard every order: the buyer confirms the read-back, and the owner approves.
``APPROVED`` is reachable only from ``AWAITING_OWNER_APPROVAL`` and only with the
``OWNER_APPROVED`` reason, so no code path can approve an order without recording that the owner
did. Every transition returns a new ``Order`` with ``version`` bumped, which invalidates buttons
that carry the old version.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import UTC, datetime

from thokdesk.domain import Order, OrderAction, OrderStatus, ReasonCode

S = OrderStatus

TRANSITIONS: Mapping[OrderStatus, frozenset[OrderStatus]] = {
    S.RECEIVED: frozenset(
        {
            S.NEEDS_CLARIFICATION,
            S.AWAITING_CUSTOMER_CONFIRMATION,
            S.HELD,
            S.REJECTED,
            S.CANCELLED,
        }
    ),
    S.NEEDS_CLARIFICATION: frozenset(
        {
            S.NEEDS_CLARIFICATION,  # another question round
            S.AWAITING_CUSTOMER_CONFIRMATION,
            S.HELD,
            S.REJECTED,
            S.CANCELLED,
            S.EXPIRED,
        }
    ),
    S.AWAITING_CUSTOMER_CONFIRMATION: frozenset(
        {
            S.AWAITING_CUSTOMER_CONFIRMATION,  # buyer changed the order: new read-back
            S.AWAITING_OWNER_APPROVAL,  # buyer tapped "Haan"
            S.NEEDS_CLARIFICATION,
            S.HELD,
            S.REJECTED,
            S.CANCELLED,
            S.EXPIRED,
        }
    ),
    S.AWAITING_OWNER_APPROVAL: frozenset(
        {
            S.APPROVED,  # owner approves (needs ReasonCode.OWNER_APPROVED)
            S.REJECTED,
            S.AWAITING_CUSTOMER_CONFIRMATION,  # owner edited: buyer re-confirms
            S.HELD,  # the credit recheck at approval failed
            S.CANCELLED,
            S.EXPIRED,
        }
    ),
    S.HELD: frozenset({S.AWAITING_OWNER_APPROVAL, S.CANCELLED}),  # owner override or cancel
    S.APPROVED: frozenset({S.CANCELLED, S.DISPATCHED}),
    S.DISPATCHED: frozenset({S.DELIVERED}),
    S.DELIVERED: frozenset(),
    S.REJECTED: frozenset(),
    S.CANCELLED: frozenset(),
    S.EXPIRED: frozenset(),
}

TERMINAL_STATUSES: frozenset[OrderStatus] = frozenset(
    status for status, targets in TRANSITIONS.items() if not targets
)

AWAITING_CUSTOMER: frozenset[OrderStatus] = frozenset(
    {S.NEEDS_CLARIFICATION, S.AWAITING_CUSTOMER_CONFIRMATION}
)
"""Statuses in which the order waits for the shop (an answer or the read-back confirmation)."""

_REQUIRED_REASON: Mapping[OrderStatus, ReasonCode] = {S.APPROVED: ReasonCode.OWNER_APPROVED}

_STATUS_FOR_ACTION: Mapping[OrderAction, OrderStatus] = {
    OrderAction.ACCEPT: S.AWAITING_CUSTOMER_CONFIRMATION,
    OrderAction.PART_FILL: S.AWAITING_CUSTOMER_CONFIRMATION,
    OrderAction.ASK: S.NEEDS_CLARIFICATION,
    OrderAction.HOLD: S.HELD,
    OrderAction.REJECT: S.REJECTED,
}


class InvalidTransition(ValueError):
    """Raised when an order may not move from its status to the requested one."""

    def __init__(self, src: OrderStatus, dst: OrderStatus, detail: str = "") -> None:
        """Record the refused move; ``detail`` says why when the edge exists but a rule failed."""
        self.src = src
        self.dst = dst
        message = f"order may not move from {src} to {dst}"
        super().__init__(f"{message}: {detail}" if detail else message)


def can_transition(src: OrderStatus, dst: OrderStatus) -> bool:
    """True if the table has an edge from ``src`` to ``dst``."""
    return dst in TRANSITIONS[src]


def transition(
    order: Order,
    dst: OrderStatus,
    *,
    reason: ReasonCode | None = None,
    at: datetime | None = None,
) -> Order:
    """Return a copy of ``order`` in status ``dst`` with ``version`` + 1 and ``updated_at`` set.

    ``reason`` is appended to the order's reason codes. Moving to ``APPROVED`` requires
    ``reason=ReasonCode.OWNER_APPROVED``. ``at`` defaults to the current UTC time.

    Raises:
        InvalidTransition: the edge is not in the table, or a required reason is missing.
    """
    src = order.status
    if not can_transition(src, dst):
        raise InvalidTransition(src, dst)
    required = _REQUIRED_REASON.get(dst)
    if required is not None and reason is not required:
        raise InvalidTransition(src, dst, f"requires reason {required}")
    codes = list(order.reason_codes)
    if reason is not None and reason not in codes:
        codes.append(reason)
    return order.model_copy(
        update={
            "status": dst,
            "version": order.version + 1,
            "updated_at": at or datetime.now(UTC),
            "reason_codes": codes,
        }
    )


def status_for_action(action: OrderAction) -> OrderStatus:
    """The status an order moves to after ``rules.decide`` returns ``action``.

    ACCEPT and PART_FILL go to the buyer's read-back, never straight to approval.
    """
    return _STATUS_FOR_ACTION[action]
