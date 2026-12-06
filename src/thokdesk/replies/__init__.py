"""Replies: render messages in the buyer's language, check every commitment, guard every send.

Public API (see ``docs/module-contracts.md`` and ``replies/README.md``):

* ``render``, ``render_negotiation``, ``render_owner_card``, ``render_notice``,
  ``render_confirmation``: deterministic templates in ``hi`` / ``hi-Latn`` / ``en``.
* ``polish``: optional LLM rephrase that reverts if any figure or product name changes.
* ``CommitmentChecker`` and ``Allowances``: every ₹ amount, number, product and promise in a
  message must trace back to the order, a verified offer or an explicit allowance.
* ``OutboundGate``: kill switch, then the checker, then the guard (fail closed).
"""

from thokdesk.replies.allowances import Allowances
from thokdesk.replies.buttons import ButtonSigner
from thokdesk.replies.commitment import CommitmentChecker, OfferVerifier
from thokdesk.replies.gate import OutboundGate
from thokdesk.replies.polish import polish
from thokdesk.replies.promises import DEFAULT_SECRET_TERMS
from thokdesk.replies.render import (
    render,
    render_confirmation,
    render_fulfilment,
    render_negotiation,
    render_notice,
    render_owner_card,
)

__all__ = [
    "DEFAULT_SECRET_TERMS",
    "Allowances",
    "ButtonSigner",
    "CommitmentChecker",
    "OfferVerifier",
    "OutboundGate",
    "polish",
    "render",
    "render_confirmation",
    "render_fulfilment",
    "render_negotiation",
    "render_notice",
    "render_owner_card",
]
