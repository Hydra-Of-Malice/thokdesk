"""The deterministic reminder planner: ledger summaries in, reminder candidates out.

No model takes part. For each shop with an overdue balance the planner copies the figures from
its ``LedgerSummary``, picks the tone tier from the oldest overdue invoice and lists every reason
that stops a follow-up now. The caller decides what to do with eligible candidates.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta

from thokdesk.domain import Customer, LedgerSummary, SenderTier
from thokdesk.followups.models import ReminderCandidate, ReminderPolicy, ReminderTier, SkipReason
from thokdesk.pricing import format_inr


def tier_for(days_overdue: int, policy: ReminderPolicy) -> ReminderTier:
    """The tone tier for a balance ``days_overdue`` days past its due date (at least 1)."""
    if days_overdue <= policy.gentle_max_days:
        return ReminderTier.GENTLE
    if days_overdue <= policy.firm_max_days:
        return ReminderTier.FIRM
    return ReminderTier.OWNER_CALL


def plan_reminders(
    customers: Iterable[Customer],
    ledgers: Mapping[str, LedgerSummary],
    *,
    policy: ReminderPolicy,
    now: datetime,
    last_followup: Mapping[str, datetime] | None = None,
    pending_claims: Iterable[str] = (),
    kill_switch: bool = False,
) -> list[ReminderCandidate]:
    """Reminder candidates for every shop with an overdue balance, most days overdue first.

    ``ledgers`` maps customer id to the shop's ledger on the business date; a shop without one is
    skipped. ``last_followup`` maps customer id to the time of its latest reminder or call task.
    ``pending_claims`` lists the shops whose "payment kar diya" still waits for the owner.

    Skip reasons, in this order: kill switch (shop tiers only; the owner's call list stays
    open), blocked or unknown shop, a pending payment claim, and the cooldown.
    """
    last = last_followup or {}
    claims = set(pending_claims)
    cooldown = timedelta(days=policy.cooldown_days)
    candidates: list[ReminderCandidate] = []
    for customer in customers:
        ledger = ledgers.get(customer.customer_id)
        if ledger is None or ledger.overdue_paise <= 0 or ledger.oldest_overdue_days <= 0:
            continue
        overdue = [inv for inv in ledger.open_invoices if inv.days_overdue(ledger.as_of) > 0]
        tier = tier_for(ledger.oldest_overdue_days, policy)
        previous = last.get(customer.customer_id)
        reasons: list[SkipReason] = []
        if kill_switch and tier is not ReminderTier.OWNER_CALL:
            reasons.append(SkipReason.KILL_SWITCH_ON)
        if customer.sender_tier is SenderTier.BLOCKED:
            reasons.append(SkipReason.BLOCKED_SHOP)
        elif customer.sender_tier is SenderTier.UNKNOWN:
            reasons.append(SkipReason.UNKNOWN_SHOP)
        if customer.customer_id in claims:
            reasons.append(SkipReason.PAYMENT_CLAIM_PENDING)
        if previous is not None and now - previous < cooldown:
            reasons.append(SkipReason.COOLDOWN)
        candidate = ReminderCandidate(
            customer_id=customer.customer_id,
            shop_name=customer.shop_name,
            contact_name=customer.contact_name,
            language=customer.preferred_language,
            tier=tier,
            overdue_paise=ledger.overdue_paise,
            outstanding_paise=ledger.outstanding_paise,
            overdue_invoices=len(overdue),
            oldest_due_on=min(inv.due_on for inv in overdue),
            days_overdue=ledger.oldest_overdue_days,
            last_followup_at=previous,
            skip_reasons=reasons,
        )
        candidates.append(candidate.model_copy(update={"why": explain(candidate, policy)}))
    candidates.sort(key=lambda c: (-c.days_overdue, -c.overdue_paise, c.customer_id))
    return candidates


def explain(candidate: ReminderCandidate, policy: ReminderPolicy) -> list[str]:
    """Plain English lines for the owner: the ledger facts, the tier and any skip reason."""
    bills = "bill" if candidate.overdue_invoices == 1 else "bills"
    lines = [
        f"{format_inr(candidate.overdue_paise)} overdue on {candidate.overdue_invoices} {bills}; "
        f"the oldest was due on {candidate.oldest_due_on.isoformat()} "
        f"({candidate.days_overdue} days ago).",
        _TIER_WHY[candidate.tier].format(gentle=policy.gentle_max_days, firm=policy.firm_max_days),
    ]
    for reason in candidate.skip_reasons:
        lines.append(_SKIP_WHY[reason].format(days=policy.cooldown_days))
    return lines


_TIER_WHY = {
    ReminderTier.GENTLE: "Up to {gentle} days late: a gentle reminder to the shop.",
    ReminderTier.FIRM: "Up to {firm} days late: a firm reminder to the shop.",
    ReminderTier.OWNER_CALL: (
        "More than {firm} days late: no message to the shop; call them yourself."
    ),
}
_SKIP_WHY = {
    SkipReason.KILL_SWITCH_ON: "Not sent: the kill switch is on.",
    SkipReason.BLOCKED_SHOP: "Not sent: this shop is blocked.",
    SkipReason.UNKNOWN_SHOP: "Not sent: this number is not a registered shop.",
    SkipReason.PAYMENT_CLAIM_PENDING: (
        "Not sent: the shop says it has paid; check its payment claim first."
    ),
    SkipReason.COOLDOWN: "Not sent: this shop was followed up in the last {days} days.",
    SkipReason.NOTHING_OVERDUE: "Not sent: nothing is overdue.",
}
