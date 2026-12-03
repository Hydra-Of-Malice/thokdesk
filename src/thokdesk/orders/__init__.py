"""Order lifecycle, persistence, idempotency and the audit log.

Public API (see ``docs/module-contracts.md``):

* :func:`can_transition`, :func:`transition`, :class:`InvalidTransition`: the state machine.
* :func:`status_for_action`: where an order goes after ``rules.decide``.
* :class:`Store`: orders, stock reservations, processed messages, fingerprints, audit chain.
* :func:`content_fingerprint`, :func:`image_fingerprint`: near-duplicate detection.
"""

from thokdesk.orders.fingerprints import content_fingerprint, image_fingerprint
from thokdesk.orders.state_machine import (
    TERMINAL_STATUSES,
    TRANSITIONS,
    InvalidTransition,
    can_transition,
    status_for_action,
    transition,
)
from thokdesk.orders.store import StaleOrderVersion, Store

__all__ = [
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
