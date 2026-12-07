"""Payment reminder text in the shop's language, and what the commitment checker may allow in it.

Templates live with every other reply in ``replies/templates`` (keys ``reminder.*``). Money comes
from ``pricing.format_inr`` and every figure from the shop's ledger, so the reminder names
exactly the amount the owner's books show. An owner-call candidate has no shop message.
"""

from __future__ import annotations

from datetime import date

from thokdesk.domain import Language, LedgerSummary, OutboundMessage
from thokdesk.followups.models import ReminderCandidate, ReminderTier
from thokdesk.pricing import format_inr
from thokdesk.replies import Allowances
from thokdesk.replies.templates import en, hi, hi_latn, phrase

MESSAGE_KIND = "payment_reminder"

_MONTHS = {
    Language.HINDI: hi.MONTHS,
    Language.HINGLISH: hi_latn.MONTHS,
    Language.ENGLISH: en.MONTHS,
}


def due_text(language: Language, day: date) -> str:
    """A due date as the shop reads it: ``"5 Dec"``, or ``"5 दिसंबर"`` in Hindi."""
    return f"{day.day} {_MONTHS[language][day.month - 1]}"


def render_reminder(
    candidate: ReminderCandidate, *, to: str, upi_id: str = ""
) -> OutboundMessage | None:
    """The reminder for a gentle or firm candidate; ``None`` for an owner call."""
    if candidate.tier is ReminderTier.OWNER_CALL:
        return None
    language = candidate.language
    name = (candidate.contact_name or "").strip()
    greet = (
        phrase(language, "reminder.greet", name=name)
        if name
        else phrase(language, "reminder.greet_plain")
    )
    body = phrase(
        language,
        f"reminder.{candidate.tier.value}",
        shop=candidate.shop_name,
        overdue=format_inr(candidate.overdue_paise),
        due=due_text(language, candidate.oldest_due_on),
        days=str(candidate.days_overdue),
    )
    parts = [f"{greet} {body}"]
    if upi_id.strip():
        parts.append(phrase(language, "reminder.upi", upi=upi_id.strip()))
    parts.append(phrase(language, "reminder.footer"))
    return OutboundMessage(to=to, text="\n".join(parts), language=language, kind=MESSAGE_KIND)


def reminder_allowances(
    candidate: ReminderCandidate, ledger: LedgerSummary, *, upi_id: str = ""
) -> Allowances:
    """What the checker may accept in ``render_reminder(candidate, ...)``: the ledger's amounts,
    the days overdue, the due date's day, the shop's names and the UPI id."""
    return Allowances.for_payment_reminder(
        ledger,
        numbers=(candidate.days_overdue, candidate.oldest_due_on.day),
        phrases=(candidate.shop_name, candidate.contact_name or "", upi_id.strip()),
    )
