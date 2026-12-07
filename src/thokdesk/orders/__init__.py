"""Order lifecycle, persistence, idempotency and the audit log.

Public API (see ``docs/module-contracts.md``):

* :func:`can_transition`, :func:`transition`, :class:`InvalidTransition`: the state machine.
* :func:`status_for_action`: where an order goes after ``rules.decide``.
* :data:`AWAITING_CUSTOMER`: the statuses in which an order waits for the shop.
* :class:`Store`: orders, stock reservations, processed messages, fingerprints, audit chain,
  and ``expire_stale`` for orders the shop never answered. ``approve_order`` rechecks credit
  and audits ``CREDIT_RECHECK_FAILED`` or ``CREDIT_OVERRIDE_USED`` when the rules fail.
* :func:`content_fingerprint`, :func:`image_fingerprint`: near-duplicate detection.
"""

from thokdesk.orders.fingerprints import content_fingerprint, image_fingerprint
from thokdesk.orders.state_machine import (
    AWAITING_CUSTOMER,
    TERMINAL_STATUSES,
    TRANSITIONS,
    InvalidTransition,
    can_transition,
    status_for_action,
    transition,
)
from thokdesk.orders.store import (
    CREDIT_OVERRIDE_USED,
    CREDIT_RECHECK_FAILED,
    StaleOrderVersion,
    Store,
)

__all__ = [
    "AWAITING_CUSTOMER",
    "CREDIT_OVERRIDE_USED",
    "CREDIT_RECHECK_FAILED",
    "TERMINAL_STATUSES",
    "TRANSITIONS",
    "InvalidTransition",
    "StaleOrderVersion",
    "Store",
    "can_transition",
    "content_fingerprint",
    "image_fingerprint",
    "status_for_action",
    "transition",
]
