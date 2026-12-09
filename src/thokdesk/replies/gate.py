"""The outbound gate: nothing reaches a customer or the owner without passing it.

Order of checks (the first failure decides; later steps do not run):

1. Kill switch: when on, every message is held (``KILL_SWITCH_ON``).
2. Commitment checker: any violation holds the message (``COMMITMENT_BLOCKED``, plus
   ``NO_APPROVAL_RECORD`` for an unapproved promise). A checker crash also holds it.
3. Guard model, if one is configured: an unsafe verdict holds the message (``GUARD_BLOCKED``).
   Fail closed: a guard error or timeout holds it too, recorded as a verdict with
   ``label="error"`` and the exception in ``raw``. Kinds in :data:`GUARD_EXEMPT_KINDS` skip
   this step: they are fixed templates with no model output and no sender text in them (the
   WhatsApp demo menu), and the guard model held them for quoting the public demo passcode.
   The commitment checker still checks every figure in them.

A held message is **replaced by nothing**: ``GateResult.released`` is ``False`` and the caller
must not send ``GateResult.message`` (it is kept only for the audit log and the dashboard). For a
customer message the caller escalates to the owner instead; there is no automatic fallback text.
"""

from __future__ import annotations

from thokdesk.domain import (
    CommitmentViolation,
    GateResult,
    GuardVerdict,
    Offer,
    Order,
    OutboundMessage,
    ReasonCode,
)
from thokdesk.providers.base import Guard
from thokdesk.replies.allowances import Allowances
from thokdesk.replies.commitment import CommitmentChecker, message_surface

GUARD_EXEMPT_KINDS = frozenset({"menu"})
"""Message kinds built only from fixed text and catalogue data, never from a model or the
sender's words: the guard model does not see them (the commitment checker still does)."""


class OutboundGate:
    """Kill switch, then commitment checker, then guard. See the module docstring.

    ``kill_switch`` is a plain attribute: set ``gate.kill_switch = True`` when the owner sends
    "BOT BAND" and every later ``release`` is held until it is switched off again.
    """

    def __init__(
        self, checker: CommitmentChecker, guard: Guard | None, *, kill_switch: bool = False
    ) -> None:
        self.checker = checker
        self.guard = guard
        self.kill_switch = kill_switch

    def release(
        self,
        message: OutboundMessage,
        *,
        order: Order | None,
        offers: list[Offer],
        allowances: Allowances | None = None,
    ) -> GateResult:
        """Decide whether ``message`` may be sent. Only ``released=True`` results may go out."""
        if self.kill_switch:
            return GateResult(
                released=False, message=message, reason_codes=[ReasonCode.KILL_SWITCH_ON]
            )
        violations = self._violations(message, order, offers, allowances)
        if violations:
            codes = [ReasonCode.COMMITMENT_BLOCKED]
            if any(v.kind == "unapproved_promise" for v in violations):
                codes.append(ReasonCode.NO_APPROVAL_RECORD)
            return GateResult(
                released=False, message=message, violations=violations, reason_codes=codes
            )
        if self.guard is None or message.kind in GUARD_EXEMPT_KINDS:
            return GateResult(released=True, message=message)
        verdict = _guard_verdict(self.guard, message)
        if not verdict.allowed:
            return GateResult(
                released=False,
                message=message,
                guard=verdict,
                reason_codes=[ReasonCode.GUARD_BLOCKED],
            )
        return GateResult(released=True, message=message, guard=verdict)

    def _violations(
        self,
        message: OutboundMessage,
        order: Order | None,
        offers: list[Offer],
        allowances: Allowances | None,
    ) -> list[CommitmentViolation]:
        try:
            return self.checker.check(message, order=order, offers=offers, allowances=allowances)
        except Exception as exc:  # fail closed: a checker that cannot decide holds the message
            return [
                CommitmentViolation(
                    kind="checker_error", text="", detail=f"{type(exc).__name__}: {exc}"
                )
            ]


def _guard_verdict(guard: Guard, message: OutboundMessage) -> GuardVerdict:
    """The guard's verdict on everything the recipient will read; an error is a block."""
    try:
        return guard.check(message_surface(message), language=message.language)
    except Exception as exc:  # fail closed: no verdict means no release
        return GuardVerdict(
            allowed=False,
            label="error",
            model=getattr(guard, "name", type(guard).__name__),
            raw=f"guard failed, message held: {type(exc).__name__}: {exc}",
        )
